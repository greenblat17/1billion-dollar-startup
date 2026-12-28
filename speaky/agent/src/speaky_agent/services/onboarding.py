import asyncio
import logging
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.onboarding import (
    Action,
    Category,
    Execution,
    GoalWrite,
    Stage,
    WriteFailed,
)
from speaky_agent.domain.turn import Claim

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Scope:
    student: StudentID
    correlation_id: str
    deadline: float
    owner: asyncio.Task[object]

    def check_active(self) -> None:
        if self.owner.cancelling() or self.owner.done():
            raise asyncio.CancelledError
        if asyncio.get_running_loop().time() >= self.deadline:
            raise TimeoutError


class GoalCore(Protocol):
    async def execution(
        self, scope: Scope, action: Action, grant: Execution
    ) -> None: ...
    async def save(self, scope: Scope, write: GoalWrite, grant: Execution) -> bool:
        """Return False only for confirmed absence after a lost response."""
        ...


class OnboardingStore(Protocol):
    async def stage(self, claim: Claim) -> Stage: ...
    async def prepare(self, claim: Claim, write: GoalWrite) -> Execution: ...
    async def renew(self, claim: Claim) -> Execution: ...
    async def confirm(self, claim: Claim, event: UUID) -> None: ...


@dataclass
class Onboarding:
    core: GoalCore
    store: OnboardingStore
    scope: Scope
    claim: Claim
    grant: Execution | None = None
    _tool: asyncio.Task[object] | None = None

    async def restore(self, goal: str | None) -> Stage:
        if goal is not None:
            # Core may have committed before a previous Agent process stopped.
            await self.store.confirm(self.claim, self.claim.turn_id)
            return Stage.GOAL_KNOWN
        await self.guard(Stage.ASK_GOAL)
        return Stage.ASK_GOAL

    async def guard(self, applied: Stage) -> None:
        if await self.store.stage(self.claim) != applied:
            raise RuntimeError("Stale onboarding configuration")

    def cancel_tool(self) -> None:
        if self._tool is not None:
            self._tool.cancel()

    async def save(self, category: Category, text: str) -> None:
        self.scope.check_active()
        self._tool = asyncio.current_task()
        try:
            # LiveKit runs tools in separate tasks and drains them on close.
            async with asyncio.timeout_at(self.scope.deadline):
                await self._write(category, text)
        finally:
            self._tool = None

    async def _write(self, category: Category, text: str) -> None:
        write = GoalWrite(self.scope.student, self.claim.turn_id, category, text)
        self.grant = await self.store.prepare(self.claim, write)
        await self.core.execution(self.scope, "register", self.grant)
        await self.guard(Stage.ASK_GOAL)
        if not await self.core.save(self.scope, write, self.grant):
            # Extend a still-live claim for the one permitted retry.
            self.scope.check_active()
            self.grant = await self.store.renew(self.claim)
            await self.core.execution(self.scope, "renew", self.grant)
            await self.guard(Stage.ASK_GOAL)
            if not await self.core.save(self.scope, write, self.grant):
                raise WriteFailed
        await self.store.confirm(self.claim, write.operation_id)

    async def release(self) -> None:
        if self.grant is not None:
            try:
                await self.core.execution(self.scope, "release", self.grant)
            except WriteFailed:
                # The outstanding grant expires at its existing deadline.
                logger.warning("Core did not acknowledge execution release")
