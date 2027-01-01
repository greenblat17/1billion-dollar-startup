import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

from speaky_agent.domain.history import QuestionTopic
from speaky_agent.domain.onboarding import Category, ProfileAnswer, Stage
from speaky_agent.domain.profile import (
    Assessment,
    NextStep,
    Observation,
    QuestionStatus,
    SelfAssessment,
    Skill,
    StudentContext,
    Topic,
    TrialIntent,
    TrialState,
    next_step,
    profile_changes,
    source_quote,
    trial_decision,
)
from speaky_agent.domain.trial import Schedule
from speaky_agent.services.context_builder import ContextInput, build_onboarding_context
from speaky_agent.services.onboarding import Onboarding

from .trial import TimeChoice, TimeIssue, TrialTime

logger = logging.getLogger(__name__)


class Structured(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ReportedSkill(Structured):
    skill: Skill | Literal["reading", "writing", "other"]
    assessment: Assessment | Literal["goal", "context"]
    description: str


class Facts(Structured):
    act: Literal[
        "ordinary", "question", "acknowledgement", "support", "wording", "now"
    ] = "ordinary"
    requested_lesson_quote: str | None = None
    invitation_quote: str | None = None
    invalid_time: bool = False
    category: Category | None = None
    goal_quote: str | None = None
    level: SelfAssessment | Literal["retract"] | None = None
    level_quote: str | None = None
    experience: str | None = None
    setback_quote: str | None = None
    preferred_address: str | None = None
    desired_result: str | None = None
    deadline: str | None = None
    availability: str | None = None
    trial_intent: TrialIntent | None = None
    trial_quote: str | None = None
    skills: list[ReportedSkill] | None = None
    corrections: list[Observation] | None = None
    skip_quote: str | None = None
    unknown: list[Topic] | None = None
    declined: list[Topic] | None = None
    schedule: TimeChoice | None = None
    confirm_time_quote: str | None = None

    @property
    def skill_labels(self) -> list[tuple[str, str]]:
        return sorted((item.skill, item.assessment) for item in self.skills or [])

    def only_skills(self) -> bool:
        return bool(self.skills) and self.model_dump(exclude_defaults=True).keys() == {
            "skills"
        }


class Draft(Structured):
    text: str
    topic: QuestionTopic | Literal["none"] = "none"
    quote: str | None = None
    proposed_at: AwareDatetime | None = None
    proposed_zone: str | None = None


@dataclass(frozen=True)
class AppliedFacts:
    stage: Stage
    goal: Category | None
    profile: ProfileAnswer

    @property
    def saved(self) -> bool:
        return bool(
            self.goal
            or self.profile.changes
            or self.profile.outcomes
            or self.profile.trial_decision
        )


class DialogueState:
    def __init__(
        self,
        workflow: Onboarding,
        text: str,
        context: StudentContext,
        now: Callable[[], datetime],
    ) -> None:
        self.booking = TrialTime(
            now, context, text, received_at=workflow.claim.received_at
        )
        self.workflow = workflow
        self.text = text
        self.profile = context.profile
        self.trial: TrialState = context.trial
        self.events = dict(context.question_events)
        self._obstacle = False
        self.context = context
        self.act: str = "ordinary"

    @property
    def questions(self) -> dict[Topic, QuestionStatus]:
        return self.profile.questions(self.events)

    @property
    def step(self) -> NextStep:
        step = next_step(self.profile, self.questions, self.trial)
        if (
            self._obstacle
            and isinstance(step, tuple)
            and step[0] in ("strength", "weakness")
        ):
            return "offer_trial"
        if (
            self.act == "acknowledgement"
            and step == ("strength",)
            and self.questions.get("weakness") == "asked"
            and self.context.last_question is None
        ):
            return ("weakness",)
        return step

    @property
    def action(self) -> str:
        step = self.step
        if isinstance(step, tuple) or step in ("offer_trial", "offered"):
            if self.act in ("support", "wording"):
                return self.act
            if self.act == "question":
                return "reply"
        return step[0] if isinstance(step, tuple) else step

    def _context_input(self) -> ContextInput:
        previous = self.context.last_question
        return ContextInput(
            profile=self.profile,
            questions=self.questions,
            trial=self.trial,
            step=self.action,
            last_question=previous.topic if previous else None,
            proposal=self.booking.proposal,
        )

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

    def needs_quotes(self, facts: Facts) -> bool:
        return (
            facts.only_skills()
            and self.trial == "intro"
            and bool(self.profile.goal)
            and any(
                source_quote(self.text, item.description) is None
                for item in facts.skills or []
            )
        )

    def answer(self, data: Facts) -> tuple[Category | None, ProfileAnswer]:
        category = data.category if source_quote(self.text, data.goal_quote) else None
        outcomes: dict[Topic, QuestionStatus] = {}
        skip = data.skip_quote
        if source_quote(self.text, skip):
            outcomes.update({topic: "unknown" for topic in data.unknown or []})
            outcomes.update({topic: "declined" for topic in data.declined or []})
        level = data.level
        if level == "retract" and source_quote(self.text, data.level_quote):
            outcomes["level"] = "unknown"
        skills = data.skills or []
        experience = data.experience
        changes = profile_changes(
            self.profile,
            self.text,
            level=level,
            level_quote=data.level_quote,
            experience=experience,
            preferred_address=data.preferred_address,
            desired_result=data.desired_result,
            deadline=data.deadline,
            availability=data.availability,
            skills=[
                Observation(item.skill, item.assessment, item.description)
                for item in skills
                if item.skill not in ("reading", "writing", "other")
                and item.assessment in ("strength", "weakness")
            ],
            corrections=data.corrections or [],
            outcomes=outcomes,
            skip_quote=skip,
        )
        self._obstacle = any(
            item.skill == "other"
            and item.assessment == "weakness"
            and source_quote(self.text, item.description)
            for item in skills
        ) or bool(
            experience != data.setback_quote
            and source_quote(self.text, experience)
            and source_quote(self.text, data.setback_quote)
        )
        if any(
            item.skill in ("reading", "writing")
            and item.assessment == "weakness"
            and source_quote(self.text, item.description)
            for item in skills
        ):
            outcomes.setdefault("weakness", "answered")
        decision = trial_decision(
            self.trial,
            self.text,
            data.trial_intent,
            data.trial_quote,
            requested_lesson_quote=data.requested_lesson_quote,
            delivered_invitation=self.context.delivered_invitation,
            invitation_quote=data.invitation_quote,
        )
        return category, ProfileAnswer(
            data.model_dump_json(exclude_defaults=True), changes, outcomes, decision
        )

    def schedule(self, facts: Facts) -> Schedule | TimeIssue | None:
        if self.trial != "consented" or not self.profile.goal:
            return None
        if facts.act == "now":
            return TimeIssue.NOW
        if facts.invalid_time:
            return TimeIssue.INVALID
        if (
            facts.confirm_time_quote
            and not facts.schedule
            and self.context.trial == "consented"
        ):
            return self.booking.confirm(facts.confirm_time_quote)
        if facts.schedule and not facts.confirm_time_quote:
            return self.booking.resolve(facts.schedule)
        if facts.schedule or facts.confirm_time_quote:
            return TimeIssue.INVALID
        return None

    async def apply(self, facts: Facts, call_id: str) -> AppliedFacts:
        self.act = facts.act
        category, answer = self.answer(facts)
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
            self.events.update(answer.outcomes)
            if answer.trial_decision is not None:
                self.trial = answer.trial_decision
        return result
