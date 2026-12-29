import asyncio
import logging
from typing import Protocol
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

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
from speaky_agent.domain.profile import AskedTopic, Profile
from speaky_agent.domain.trial import Booking, Lesson, Schedule, TrialWrite
from speaky_agent.domain.turn import Claim

from .context import Core, Scope

logger = logging.getLogger(__name__)


class OnboardingStore(Protocol):
    async def booking(self, claim: Claim) -> Booking | None: ...
    async def trial_execution(
        self, claim: Claim, write: TrialWrite, *, register: bool
    ) -> Execution: ...
    async def resolve_trial(
        self, claim: Claim, write: TrialWrite, lesson_id: str | None
    ) -> None: ...
    async def stage(self, claim: Claim) -> Stage: ...
    async def prepare(
        self,
        claim: Claim,
        goal: GoalWrite | None,
        answer: ProfileAnswer | None,
        call_id: str,
        expected: Stage,
    ) -> tuple[Execution, ProfileWrite | None]: ...
    async def asked(self, claim: Claim, topics: tuple[AskedTopic, ...]) -> None: ...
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
        self._tool: asyncio.Task[object] | None = None

    async def reconcile(self) -> None:
        for write in await self.store.pending(self.claim):
            try:
                confirmed = await self.core.lookup(self.scope, write)
            except WriteFailed:
                raise ConnectionError(
                    "Previous onboarding write is unresolved"
                ) from None
            await self.store.resolve(self.claim, write, confirmed)

    async def restore(self, goal: str | None) -> Stage:
        if goal is not None:
            # A pre-existing profile is not evidence of a local command.
            await self.store.confirm(self.claim, None)
            self._stage = Stage.GOAL_KNOWN
        else:
            await self.guard(Stage.ASK_GOAL)
            self._stage = Stage.ASK_GOAL
        return self._stage

    async def asked(self, topics: tuple[AskedTopic, ...]) -> None:
        await self.store.asked(self.claim, topics)

    async def current_profile(self, *, require_goal: bool = True) -> Profile:
        profile = await self.core.context(self.scope.student, self.scope.correlation_id)
        if require_goal and profile.goal is None:
            raise ConnectionError("Missing goal after Core confirmation")
        return profile

    async def guard(self, applied: Stage) -> None:
        if await self.store.stage(self.claim) != applied:
            raise RuntimeError("Stale onboarding configuration")

    def cancel_tool(self) -> None:
        if self._tool is not None:
            self._tool.cancel()

    async def save(
        self,
        category: Category | None,
        text: str,
        call_id: str,
        answer: ProfileAnswer | None = None,
    ) -> None:
        self.scope.check_active()
        self._tool = asyncio.current_task()
        try:
            # LiveKit runs tools in separate tasks and drains them on close.
            async with asyncio.timeout_at(self.scope.deadline):
                await self._write(category, text, call_id, answer)
        finally:
            self._tool = None

    async def _write(
        self,
        category: Category | None,
        text: str,
        call_id: str,
        answer: ProfileAnswer | None,
    ) -> None:
        stage = self._stage
        if stage is None:
            raise RuntimeError("Onboarding not restored")
        goal = (
            GoalWrite(self.scope.student, self.claim.turn_id, category, text)
            if category
            else None
        )
        grant, profile = await self.store.prepare(
            self.claim, goal, answer, call_id, stage
        )
        if not goal and not profile:
            return
        self._grant = grant
        await self.core.execution(self.scope, "register", grant)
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
            await self.guard(stage)
            if not await self.core.save(self.scope, write, self._grant):
                await self.store.resolve(self.claim, write, False)
                raise WriteFailed
        await self.store.resolve(self.claim, write, True)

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
                return await self._confirmation(booking)
            lesson = await self.core.trial_result(self.scope, booking.command)
            if lesson is not None:
                return await self._confirmed(booking.command, lesson)
            self._missing_trial = booking.command
            return None
        except WriteFailed:
            return UNRESOLVED

    async def discard_missing_trial(self) -> None:
        if self._missing_trial is not None:
            await self.store.resolve_trial(self.claim, self._missing_trial, None)
            self._missing_trial = None

    async def schedule_trial(self, schedule: Schedule) -> str:
        write = self._missing_trial
        if write is not None and write.schedule == schedule:
            self._missing_trial = None
        else:
            await self.discard_missing_trial()
            write = TrialWrite(uuid4(), schedule)
        try:
            return await self._book(write)
        except WriteFailed:
            return UNRESOLVED

    async def _book(self, write: TrialWrite) -> str:
        self.scope.check_active()
        execution = await self.store.trial_execution(
            self.claim, write, register=self._grant is None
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
        await self.store.resolve_trial(self.claim, write, None)
        if result == "TRIAL_USED":
            return "Пробный урок уже использован. Новую запись создать не могу."
        if result == "LESSON_CONFLICT":
            return "Это время занято. Когда ещё тебе удобно провести пробный урок?"
        return "На это время записаться не получилось. Какие дата, время и часовой пояс тебе подойдут?"

    async def _confirmed(self, write: TrialWrite, lesson: Lesson) -> str:
        await self.store.resolve_trial(self.claim, write, lesson.lesson_id)
        booking = await self.store.booking(self.claim)
        if booking is None:
            raise RuntimeError("Missing confirmed booking")
        return await self._confirmation(booking)

    async def _confirmation(self, booking: Booking) -> str:
        current = await self.core.current_trial(self.scope)
        if current is None or current.lesson_id != booking.lesson_id:
            return "Не могу подтвердить актуальное время пробного урока."
        if current.status == "in_progress":
            return "Пробный урок уже идёт."
        local = current.schedule.starts_at.astimezone(
            ZoneInfo(current.schedule.timezone)
        )
        when = f"{local:%d.%m.%Y в %H:%M} ({current.schedule.timezone})"
        if booking.completed_at is not None:
            return f"Твой пробный урок запланирован на {when}."
        if booking.final_message_id is not None:
            return f"В расписании уже есть пробный урок на {when}."
        self.final_workflow_id = booking.workflow_id
        return f"Запись на пробный урок подтверждена! Жду тебя {when}."


UNRESOLVED = "Пока не удалось проверить запись на пробный урок. Напиши /start, чтобы проверить ещё раз."
