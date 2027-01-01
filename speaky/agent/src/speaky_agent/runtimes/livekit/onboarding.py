import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, NonNegativeInt

from speaky_agent.domain.onboarding import Category, ProfileAnswer, Stage
from speaky_agent.domain.profile import (
    Assessment,
    Observation,
    SelfAssessment,
    Skill,
    StudentContext,
    TrialAction,
    TrialState,
    profile_changes,
)
from speaky_agent.domain.trial import Schedule
from speaky_agent.services.context_builder import ContextInput, build_onboarding_context
from speaky_agent.services.onboarding import Onboarding

from .trial import TimeChoice, TimeIssue, TrialTime

logger = logging.getLogger(__name__)


class Structured(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, str_min_length=1
    )


class ReportedSkill(Structured):
    skill: Skill
    assessment: Assessment
    description: str


class Facts(Structured):
    category: Category | None = None
    level: SelfAssessment | Literal["retract"] | None = None
    experience: str | None = None
    preferred_address: str | None = None
    desired_result: str | None = None
    deadline: str | None = None
    availability: str | None = None
    skills: list[ReportedSkill] | None = None
    remove_skills: list[NonNegativeInt] | None = None
    trial: TrialAction | None = None
    schedule: TimeChoice | None = None
    confirm_time: bool = False
    start_now: bool = False


@dataclass(frozen=True)
class AppliedFacts:
    stage: Stage
    goal: Category | None
    profile: ProfileAnswer

    @property
    def saved(self) -> bool:
        return bool(self.goal or self.profile.changes or self.profile.trial_decision)


class DialogueState:
    def __init__(
        self,
        workflow: Onboarding,
        text: str,
        context: StudentContext,
        now: Callable[[], datetime],
    ) -> None:
        self.booking = TrialTime(now, context, received_at=workflow.claim.received_at)
        self.workflow = workflow
        self.text = text
        self.profile = context.profile
        self.trial: TrialState = context.trial
        self.context = context

    @property
    def step(self) -> str:
        if self.trial in ("declined", "stopped"):
            return self.trial
        if not self.profile.goal:
            return "ask_goal"
        return "schedule_trial" if self.trial == "consented" else "intro"

    def _context_input(self) -> ContextInput:
        return ContextInput(self.profile, self.trial, self.step, self.booking.proposal)

    def snapshot(self) -> str:
        return self._context_input().snapshot()

    def instructions(
        self, issue: TimeIssue | None = None, *, tools: bool = False
    ) -> str:
        context = build_onboarding_context(
            self._context_input(), issue.name if issue else None, tools=tools
        )
        logger.info(
            "Onboarding turn_id=%s prompt_hash=%s",
            self.workflow.claim.turn_id,
            context.prompt_hash,
        )
        return f"{context.instructions}\n{context.data}"

    def answer(self, data: Facts) -> ProfileAnswer:
        changes = profile_changes(
            self.profile,
            level=data.level,
            experience=data.experience,
            preferred_address=data.preferred_address,
            desired_result=data.desired_result,
            deadline=data.deadline,
            availability=data.availability,
            skills=[
                Observation(item.skill, item.assessment, item.description)
                for item in data.skills or []
            ],
            remove_skills=data.remove_skills or [],
        )
        return ProfileAnswer(
            data.model_dump_json(exclude_defaults=True),
            changes,
            self.context.trial_decision(data.trial),
        )

    def schedule(self, facts: Facts) -> Schedule | TimeIssue | None:
        if self.step != "schedule_trial":
            return None
        if facts.start_now:
            return TimeIssue.NOW
        if facts.confirm_time:
            if facts.schedule or self.context.trial != "consented":
                return TimeIssue.INVALID
            return self.booking.confirm()
        if facts.schedule:
            return self.booking.resolve(facts.schedule)
        return None

    async def apply(self, facts: Facts, call_id: str) -> AppliedFacts:
        answer = self.answer(facts)
        category = facts.category
        result = AppliedFacts(
            Stage.GOAL_KNOWN if self.profile.goal or category else Stage.ASK_GOAL,
            category,
            answer,
        )
        if result.saved:
            await self.workflow.save(category, self.text, call_id, answer)
            if category or answer.changes:
                self.profile = await self.workflow.current_profile(
                    require_goal=self.context.profile.goal is not None
                    or category is not None
                )
            if answer.trial_decision is not None:
                self.trial = answer.trial_decision
        return result
