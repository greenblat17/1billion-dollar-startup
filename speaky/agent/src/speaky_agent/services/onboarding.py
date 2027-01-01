import logging
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID, uuid4

from speaky_agent.domain.history import ToolCall, ToolExchange, tool_output
from speaky_agent.domain.ids import WorkflowID
from speaky_agent.domain.onboarding import (
    Category,
    Execution,
    GoalWrite,
    ProfileAnswer,
    ProfileWrite,
    Stage,
    Write,
    WriteFailed,
)
from speaky_agent.domain.profile import Profile
from speaky_agent.domain.trial import Booking, Lesson, Rejection, Schedule, TrialWrite
from speaky_agent.domain.turn import Claim, Reply

from .context import Core, Scope

logger = logging.getLogger(__name__)


def _format_trial_time(schedule: Schedule) -> str:
    return f"{schedule.local_start:%d.%m.%Y в %H:%M} ({schedule.timezone})"


def time_proposal(schedule: Schedule) -> Reply:
    return Reply(f"Подойдёт {_format_trial_time(schedule)}?", schedule)


@dataclass(frozen=True)
class TrialResult:
    code: Rejection | Literal["CONFIRMED", "UNKNOWN", "IN_PROGRESS"]
    message: str
    confirmed_time: str | None = None

    @property
    def output(self) -> str:
        return tool_output(self.code, message=self.message)


class OnboardingStore(Protocol):
    async def booking(self, claim: Claim) -> Booking | None: ...
    async def trial_execution(
        self, claim: Claim, write: TrialWrite, call: ToolCall, *, register: bool
    ) -> Execution: ...
    async def resolve_trial(
        self,
        claim: Claim,
        write: TrialWrite,
        lesson_id: str | None,
        *,
        rejection: str | None = None,
    ) -> None: ...
    async def record_trial_output(
        self, claim: Claim, write: TrialWrite, output: str
    ) -> None: ...
    async def stage(self, claim: Claim) -> Stage: ...
    async def prepare(
        self,
        claim: Claim,
        goal: GoalWrite | None,
        answer: ProfileAnswer,
        exchange: ToolExchange,
        expected: Stage,
        *,
        register: bool,
    ) -> tuple[Execution, ProfileWrite | None]: ...
    async def profile_execution(
        self, claim: Claim, write: ProfileWrite, *, register: bool
    ) -> tuple[Stage, Execution] | None: ...
    async def begin_profile_retry(
        self, claim: Claim, expected: Stage, write: ProfileWrite, grant: Execution
    ) -> None: ...
    async def begin_write(
        self, claim: Claim, expected: Stage, write: Write
    ) -> None: ...
    async def pending(self, claim: Claim) -> list[Write]: ...
    async def resolve(self, claim: Claim, write: Write, confirmed: bool) -> None: ...
    async def renew(self, claim: Claim, expected: Stage) -> Execution: ...
    async def confirm(self, claim: Claim, event: UUID | None) -> None: ...


class Onboarding:
    def __init__(
        self, core: Core, store: OnboardingStore, scope: Scope, claim: Claim
    ) -> None:
        self.core = core
        self.store = store
        self.scope = scope
        self.claim = claim
        self.final_workflow_id: WorkflowID | None = None
        self._stage: Stage | None = None
        self._grant: Execution | None = None
        self._missing_trial: TrialWrite | None = None

    async def reconcile(self) -> None:
        for write in await self.store.pending(self.claim):
            try:
                confirmed = await self.core.lookup(self.scope, write)
                if not confirmed and isinstance(write, ProfileWrite):
                    confirmed = await self._recover_profile(write)
            except WriteFailed:
                raise ConnectionError(
                    "Previous onboarding write is unresolved"
                ) from None
            await self.store.resolve(self.claim, write, confirmed)

    async def _recover_profile(self, write: ProfileWrite) -> bool:
        self.scope.check_active()
        execution = await self.store.profile_execution(
            self.claim, write, register=self._grant is None
        )
        if execution is None:
            return False
        stage, grant = execution
        await self._register(grant)
        return await self._retry_profile(write, stage, grant)

    async def _register(self, grant: Execution) -> None:
        if self._grant is None:
            self._grant = grant
            await self.core.execution(self.scope, "register", grant)
        elif self._grant != grant:
            raise RuntimeError("Stale onboarding execution")

    async def restore(self, goal: str | None) -> Stage:
        if goal is not None:
            # A pre-existing profile is not evidence of a local command.
            await self.store.confirm(self.claim, None)
            self._stage = Stage.GOAL_KNOWN
        else:
            await self.guard(Stage.ASK_GOAL)
            self._stage = Stage.ASK_GOAL
        return self._stage

    async def current_profile(self, *, require_goal: bool = True) -> Profile:
        profile = await self.core.context(self.scope.student, self.scope.correlation_id)
        if require_goal and profile.goal is None:
            raise ConnectionError("Missing goal after Core confirmation")
        return profile

    async def guard(self, applied: Stage) -> None:
        if await self.store.stage(self.claim) != applied:
            raise RuntimeError("Stale onboarding configuration")

    async def save(
        self,
        category: Category | None,
        text: str,
        exchange: ToolExchange,
        answer: ProfileAnswer,
    ) -> None:
        self.scope.check_active()
        stage = self._stage
        if stage is None:
            raise RuntimeError("Onboarding not restored")
        goal = (
            GoalWrite(self.scope.student, self.claim.turn_id, category, text)
            if category
            else None
        )
        grant, profile = await self.store.prepare(
            self.claim, goal, answer, exchange, stage, register=self._grant is None
        )
        if not goal and not profile:
            return
        await self._register(grant)
        if goal:
            await self._commit(goal, stage)
            stage = Stage.GOAL_KNOWN
        if profile:
            await self._commit(profile, stage)

    async def _commit(self, write: Write, stage: Stage) -> None:
        if self._grant is None:
            raise RuntimeError("Missing execution")
        await self.store.begin_write(self.claim, stage, write)
        if not await self.core.save(self.scope, write, self._grant):
            self.scope.check_active()
            self._grant = await self.store.renew(self.claim, stage)
            await self.core.execution(self.scope, "renew", self._grant)
            if isinstance(write, ProfileWrite):
                confirmed = await self._retry_profile(write, stage, self._grant)
            else:
                await self.guard(stage)
                confirmed = await self.core.save(self.scope, write, self._grant)
            if not confirmed:
                await self.store.resolve(self.claim, write, False)
                raise WriteFailed
        await self.store.resolve(self.claim, write, True)

    async def _retry_profile(
        self, write: ProfileWrite, stage: Stage, grant: Execution
    ) -> bool:
        self.scope.check_active()
        await self.store.begin_profile_retry(self.claim, stage, write, grant)
        return await self.core.save(self.scope, write, grant)

    async def release(self) -> None:
        if self._grant is not None:
            try:
                await self.core.execution(self.scope, "release", self._grant)
            except WriteFailed:
                # The outstanding grant expires at its existing deadline.
                logger.warning("Core did not acknowledge execution release")

    async def restore_trial(self) -> str | None:
        booking = await self.store.booking(self.claim)
        if booking is None:
            return None
        try:
            if booking.lesson_id is not None:
                return (await self._confirmation(booking)).message
            lesson = await self.core.trial_result(self.scope, booking.command)
            if lesson is not None:
                return (await self._confirmed(booking.command, lesson)).message
            self._missing_trial = booking.command
            return None
        except WriteFailed:
            return UNRESOLVED

    async def discard_missing_trial(self) -> None:
        if self._missing_trial is not None:
            await self.store.resolve_trial(self.claim, self._missing_trial, None)
            self._missing_trial = None

    async def schedule_trial(self, schedule: Schedule, call: ToolCall) -> TrialResult:
        write = self._missing_trial
        if write is not None and write.schedule == schedule:
            self._missing_trial = None
        else:
            await self.discard_missing_trial()
            write = TrialWrite(uuid4(), schedule)
        try:
            return await self._book(write, call)
        except WriteFailed:
            return TrialResult("UNKNOWN", UNRESOLVED)

    async def _book(self, write: TrialWrite, call: ToolCall) -> TrialResult:
        self.scope.check_active()
        execution = await self.store.trial_execution(
            self.claim, write, call, register=self._grant is None
        )
        if self._grant is None:
            self._grant = execution
            await self.core.execution(self.scope, "register", execution)
        result = await self.core.schedule_trial(self.scope, write, execution)
        if result is None:
            self.scope.check_active()
            self._grant = await self.store.renew(self.claim, Stage.GOAL_KNOWN)
            await self.core.execution(self.scope, "renew", self._grant)
            result = await self.core.schedule_trial(self.scope, write, self._grant)
            if result is None:
                raise WriteFailed
        if isinstance(result, Lesson):
            return await self._confirmed(write, result)
        rejection = self._rejection(result)
        await self.store.resolve_trial(
            self.claim, write, None, rejection=rejection.output
        )
        return rejection

    @staticmethod
    def _rejection(result: Rejection) -> TrialResult:
        if result == "TRIAL_USED":
            return TrialResult(
                result, "Пробный урок уже использован. Новую запись создать не могу."
            )
        if result == "LESSON_CONFLICT":
            return TrialResult(
                result, "Это время занято. Когда ещё удобно провести пробный урок?"
            )
        return TrialResult(
            result,
            "На это время записаться не получилось. Какие дата, время и часовой пояс подойдут?",
        )

    async def _confirmed(self, write: TrialWrite, lesson: Lesson) -> TrialResult:
        await self.store.resolve_trial(self.claim, write, lesson.lesson_id)
        booking = await self.store.booking(self.claim)
        if booking is None:
            raise RuntimeError("Missing confirmed booking")
        return await self._confirmation(booking)

    async def _confirmation(self, booking: Booking) -> TrialResult:
        result = await self._current_booking(booking)
        if result.code != "UNKNOWN" and booking.final_message_id is None:
            await self.store.record_trial_output(
                self.claim, booking.command, result.output
            )
        return result

    async def _current_booking(self, booking: Booking) -> TrialResult:
        current = await self.core.current_trial(self.scope)
        if current is None or current.lesson_id != booking.lesson_id:
            return TrialResult(
                "UNKNOWN", "Не могу подтвердить актуальное время пробного урока."
            )
        if current.status == "in_progress":
            return TrialResult("IN_PROGRESS", "Пробный урок уже идёт.")
        when = _format_trial_time(current.schedule)
        if booking.completed_at is not None:
            return TrialResult("CONFIRMED", f"Пробный урок запланирован на {when}.")
        if booking.final_message_id is not None:
            return TrialResult(
                "CONFIRMED", f"В расписании уже есть пробный урок на {when}."
            )
        self.final_workflow_id = booking.workflow_id
        return TrialResult(
            "CONFIRMED",
            f"Запись на пробный урок подтверждена! Встречаемся {when}.",
            confirmed_time=when,
        )


UNRESOLVED = "Пока не удалось проверить запись на пробный урок. Повторить проверку можно через /start."
