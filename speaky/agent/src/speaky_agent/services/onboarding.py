import asyncio
import logging
from typing import Protocol
from uuid import UUID

from speaky_agent.domain.onboarding import (
    Category,
    Execution,
    GoalWrite,
    Stage,
    WriteFailed,
)
from speaky_agent.domain.profile import Profile
from speaky_agent.domain.turn import Claim

from .context import Core, Scope

logger = logging.getLogger(__name__)


class OnboardingStore(Protocol):
    async def stage(self, claim: Claim) -> Stage: ...
    async def prepare(
        self, claim: Claim, write: GoalWrite, call_id: str, expected: Stage
    ) -> Execution: ...
    async def begin_write(self, claim: Claim, expected: Stage) -> None: ...
    async def pending(self, claim: Claim) -> list[GoalWrite]: ...
    async def resolve(self, claim: Claim, event: UUID, confirmed: bool) -> None: ...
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
        self._stage: Stage | None = None
        self._grant: Execution | None = None
        self._tool: asyncio.Task[object] | None = None

    async def reconcile(self) -> None:
        for write in await self.store.pending(self.claim):
            try:
                confirmed = await self.core.lookup_goal(self.scope, write)
            except WriteFailed:
                raise ConnectionError("Previous goal write is unresolved") from None
            await self.store.resolve(self.claim, write.operation_id, confirmed)

    async def restore(self, goal: str | None) -> Stage:
        if goal is not None:
            # A pre-existing profile is not evidence of a local command.
            await self.store.confirm(self.claim, None)
            self._stage = Stage.GOAL_KNOWN
        else:
            await self.guard(Stage.ASK_GOAL)
            self._stage = Stage.ASK_GOAL
        return self._stage

    async def current_profile(self) -> Profile:
        profile = await self.core.context(self.scope.student, self.scope.correlation_id)
        if profile.goal is None:
            raise ConnectionError("Missing goal after Core confirmation")
        return profile

    async def guard(self, applied: Stage) -> None:
        if await self.store.stage(self.claim) != applied:
            raise RuntimeError("Stale onboarding configuration")

    def cancel_tool(self) -> None:
        if self._tool is not None:
            self._tool.cancel()

    async def save(self, category: Category, text: str, call_id: str) -> None:
        self.scope.check_active()
        self._tool = asyncio.current_task()
        try:
            # LiveKit runs tools in separate tasks and drains them on close.
            async with asyncio.timeout_at(self.scope.deadline):
                await self._write(category, text, call_id)
        finally:
            self._tool = None

    async def _write(self, category: Category, text: str, call_id: str) -> None:
        stage = self._stage
        if stage is None:
            raise RuntimeError("Onboarding not restored")
        write = GoalWrite(self.scope.student, self.claim.turn_id, category, text)
        self._grant = await self.store.prepare(self.claim, write, call_id, stage)
        await self.core.execution(self.scope, "register", self._grant)
        await self.store.begin_write(self.claim, stage)
        if not await self.core.save(self.scope, write, self._grant):
            # Extend a still-live claim for the one permitted retry.
            self.scope.check_active()
            self._grant = await self.store.renew(self.claim, stage)
            await self.core.execution(self.scope, "renew", self._grant)
            await self.guard(stage)
            if not await self.core.save(self.scope, write, self._grant):
                raise WriteFailed
        await self.store.confirm(self.claim, write.operation_id)

    async def release(self) -> None:
        if self._grant is not None:
            try:
                await self.core.execution(self.scope, "release", self._grant)
            except WriteFailed:
                # The outstanding grant expires at its existing deadline.
                logger.warning("Core did not acknowledge execution release")
