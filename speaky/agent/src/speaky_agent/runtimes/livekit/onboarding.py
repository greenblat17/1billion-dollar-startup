import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

from speaky_agent.domain.history import QuestionTopic
from speaky_agent.domain.onboarding import Category, ProfileAnswer, Stage, WriteFailed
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
from speaky_agent.prompts.onboarding import EXTRACT as EXTRACT
from speaky_agent.prompts.onboarding import INSPECT as INSPECT
from speaky_agent.prompts.onboarding import SASHA as SASHA
from speaky_agent.prompts.onboarding import VERIFY as VERIFY
from speaky_agent.services.context_builder import ContextInput, build_onboarding_context
from speaky_agent.services.onboarding import Onboarding

from .trial import TimeChoice, TimeIssue, TrialTime

logger = logging.getLogger(__name__)


class Structured(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ReportedSkill(Structured):
    skill: Skill | Literal["reading", "writing", "other"]
    assessment: Assessment
    description: str


class Facts(Structured):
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
        return bool(self.skills) and self.model_dump(exclude_none=True).keys() == {
            "skills"
        }


class Reading(Structured):
    act: Literal["ordinary", "question", "acknowledgement", "support", "wording", "now"]
    trial_intent: TrialIntent | None
    trial_quote: str | None
    requested_lesson_quote: str | None = None
    time: Literal["none", "choice", "confirm", "invalid"]
    level: SelfAssessment | Literal["retract"] | None = None
    level_quote: str | None = None
    skip_quote: str | None = None
    unknown: list[Topic] | None = None
    declined: list[Topic] | None = None
    rejected_skills: list[int] | None = None
    rejected: list[
        Literal[
            "goal", "experience", "desired_result", "skills", "setback", "corrections"
        ]
    ]


class ReplyCheck(Structured):
    parts: list[str] | None = None
    safe: bool
    topic: QuestionTopic | Literal["none"]
    quote: str | None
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
        self.reading: Reading | None = None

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
            self.reading
            and self.reading.act == "acknowledgement"
            and step == ("strength",)
            and self.questions.get("weakness") == "asked"
            and self.context.last_question is None
        ):
            return ("weakness",)
        return step

    @property
    def action(self) -> str:
        step = self.step
        if self.reading and (
            isinstance(step, tuple) or step in ("offer_trial", "offered")
        ):
            if self.reading.act in ("support", "wording"):
                return self.reading.act
            if self.reading.act == "question":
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

    def instructions(self, issue: TimeIssue | None = None) -> str:
        context = build_onboarding_context(
            self._context_input(), issue.name if issue else None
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
        check = self.reading
        if check is None:
            raise WriteFailed
        rejected = check.rejected
        category = (
            data.category
            if "goal" not in rejected and source_quote(self.text, data.goal_quote)
            else None
        )
        outcomes: dict[Topic, QuestionStatus] = {}
        skip = check.skip_quote
        if source_quote(self.text, skip):
            outcomes.update({topic: "unknown" for topic in check.unknown or []})
            outcomes.update({topic: "declined" for topic in check.declined or []})
        level = check.level if data.level in (None, check.level) else None
        if level == "retract" and source_quote(self.text, check.level_quote):
            outcomes["level"] = "unknown"
        skills = [
            item
            for index, item in enumerate(data.skills or [])
            if "skills" not in rejected and index not in (check.rejected_skills or [])
        ]
        experience = data.experience if "experience" not in rejected else None
        changes = profile_changes(
            self.profile,
            self.text,
            level=level,
            level_quote=check.level_quote,
            experience=experience,
            preferred_address=data.preferred_address,
            desired_result=data.desired_result
            if "desired_result" not in rejected
            else None,
            deadline=data.deadline,
            availability=data.availability,
            skills=[
                Observation(item.skill, item.assessment, item.description)
                for item in skills
                if item.skill not in ("reading", "writing", "other")
            ],
            corrections=[] if "corrections" in rejected else data.corrections or [],
            outcomes=outcomes,
            skip_quote=skip,
        )
        self._obstacle = any(
            item.skill == "other"
            and item.assessment == "weakness"
            and source_quote(self.text, item.description)
            for item in skills
        ) or bool(
            "setback" not in rejected
            and experience != data.setback_quote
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
        intent = check.trial_intent
        if intent == "request" and not source_quote(
            self.text, check.requested_lesson_quote
        ):
            intent = None
        decision = trial_decision(
            self.trial,
            self.text,
            intent,
            check.trial_quote,
            verified=data.trial_intent
            if source_quote(self.text, data.trial_quote)
            else None,
            reply_to_offer=self.context.can_accept_short_reply,
        )
        return category, ProfileAnswer(
            data.model_dump_json(exclude_none=True), changes, outcomes, decision
        )

    def schedule(self, facts: Facts) -> Schedule | TimeIssue | None:
        check = self.reading
        if not check or self.trial != "consented" or not self.profile.goal:
            return None
        if check.act == "now":
            return TimeIssue.NOW
        if (
            check.time == "confirm"
            and facts.confirm_time_quote
            and not facts.schedule
            and self.context.trial == "consented"
        ):
            return self.booking.confirm(facts.confirm_time_quote)
        if check.time == "choice" and facts.schedule and not facts.confirm_time_quote:
            return self.booking.resolve(facts.schedule)
        if facts.schedule or facts.confirm_time_quote or check.time == "invalid":
            return TimeIssue.INVALID
        return None

    async def apply(self, facts: Facts, call_id: str) -> AppliedFacts:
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
