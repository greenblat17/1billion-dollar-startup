import logging
from collections.abc import Callable
from datetime import datetime

from speaky_agent.domain.history import ToolCall, ToolExchange
from speaky_agent.domain.onboarding import ProfileAnswer, Stage, WriteFailed
from speaky_agent.domain.profile import (
    StudentContext,
    TrialState,
    apply_question_updates,
    profile_changes,
)
from speaky_agent.domain.trial import Schedule, TimeIssue
from speaky_agent.dto.context import ContextInput
from speaky_agent.dto.onboarding import AppliedFacts, OnboardingInput
from speaky_agent.dto.tools import tool_output
from speaky_agent.dto.trial import TrialResult
from speaky_agent.services.context_builder import build_onboarding_context
from speaky_agent.services.onboarding import Onboarding

from .trial import TrialTime

logger = logging.getLogger(__name__)


class DialogueState:
    def __init__(
        self,
        workflow: Onboarding,
        text: str,
        context: StudentContext,
        now: Callable[[], datetime],
        applied: Stage,
    ) -> None:
        self.time = TrialTime(now, context, received_at=workflow.claim.received_at)
        self.workflow = workflow
        self.applied = applied
        self.recorded = False
        self.failed = False
        self.booking: Schedule | TrialResult | None = None
        self.text = text
        self.profile = context.profile
        self.trial: TrialState = context.trial
        self.context = context
        self.outcomes = context.question_outcomes

    @property
    def allowed(self) -> set[str]:
        if self.failed:
            return set()
        if isinstance(self.booking, Schedule):
            return {"schedule_trial_lesson"}
        if self.recorded:
            return set()
        return {"save_goal", "record_profile"}

    def reject(self, code: str) -> str:
        self.failed = True
        return tool_output(code)

    @property
    def step(self) -> str:
        if self.trial in ("declined", "stopped"):
            return self.trial
        if not self.profile.goal:
            return "ask_goal"
        return "schedule_trial" if self.trial == "consented" else "intro"

    def instructions(
        self, issue: TimeIssue | None = None, *, tools: bool = False
    ) -> str:
        inputs = ContextInput(
            self.profile, self.trial, self.step, self.time.proposal, self.outcomes
        )
        context = build_onboarding_context(
            inputs, issue.name if issue else None, tools=tools
        )
        logger.info(
            "Onboarding turn_id=%s prompt_hash=%s",
            self.workflow.claim.turn_id,
            context.prompt_hash,
        )
        return f"{context.instructions}\n{context.data}"

    def answer(self, data: OnboardingInput) -> ProfileAnswer:
        changes = profile_changes(
            self.profile,
            level=data.level,
            experience=data.experience,
            preferred_address=data.preferred_address,
            desired_result=data.desired_result,
            deadline=data.deadline,
            availability=data.availability,
            skills=data.skills,
            remove_skills=data.remove_skills,
        )
        return ProfileAnswer(
            changes,
            self.context.trial_decision(data.trial),
            data.question_updates(self.outcomes),
        )

    def valid_removals(self, facts: OnboardingInput) -> bool:
        return all(
            index < len(self.profile.self_reported_skills)
            for index in facts.remove_skills
        )

    def advance(
        self, stage: Stage, facts: OnboardingInput
    ) -> Schedule | TimeIssue | None:
        self.applied = stage
        self.recorded = True
        if self.step != "schedule_trial":
            return None
        if facts.start_now:
            return TimeIssue.NOW
        if facts.confirm_time:
            if facts.schedule or self.context.trial != "consented":
                return TimeIssue.INVALID
            choice = self.time.confirm()
        elif facts.schedule:
            choice = self.time.resolve(facts.schedule)
        else:
            return None
        if isinstance(choice, Schedule):
            self.booking = choice
        return choice

    async def book(
        self, agreed: Schedule, starts_at: datetime, timezone: str, call: ToolCall
    ) -> str:
        if (
            starts_at != agreed.starts_at
            or timezone != agreed.timezone
            or agreed.starts_at <= self.time.now()
        ):
            return self.reject("INVALID_TIME")
        await self.workflow.guard(Stage.GOAL_KNOWN)
        self.booking = await self.workflow.schedule_trial(agreed, call)
        return self.booking.output

    async def apply(self, facts: OnboardingInput, call: ToolCall) -> AppliedFacts:
        answer = self.answer(facts)
        category = facts.category
        saved = bool(
            category
            or answer.changes
            or answer.trial_decision
            or answer.question_updates
        )
        trial = answer.trial_decision or self.trial
        output = tool_output(
            "SAVED" if saved else "NO_CHANGE",
            goal=category,
            profile_fields=list(answer.changes),
            trial=trial,
        )
        try:
            await self.workflow.save(
                category, self.text, ToolExchange(call, output), answer
            )
        except WriteFailed:
            self.outcomes = apply_question_updates(
                self.outcomes, answer.question_updates, confirmed=not answer.changes
            )
            raise
        self.outcomes = apply_question_updates(
            self.outcomes, answer.question_updates, confirmed=True
        )
        if category or answer.changes:
            self.profile = await self.workflow.current_profile(
                require_goal=self.context.profile.goal is not None
                or category is not None
            )
        self.trial = trial
        return AppliedFacts(
            Stage.GOAL_KNOWN if self.profile.goal else Stage.ASK_GOAL, output
        )
