import asyncio
import logging
from typing import Protocol

from speaky_agent.domain.delivery import Receipt
from speaky_agent.domain.ids import RequestID, StudentID
from speaky_agent.domain.profile import StudentContext
from speaky_agent.domain.turn import (
    Batch,
    Claim,
    Reply,
    Result,
    Start,
    Turn,
    TurnError,
)
from speaky_agent.services.context import ContextService
from speaky_agent.services.onboarding import Onboarding, OnboardingStore
from speaky_agent.services.scope import Scope
from speaky_agent.services.turn import TurnService

logger = logging.getLogger(__name__)


class Model(Protocol):
    async def generate(
        self, context: StudentContext, incoming: Start | Batch, onboarding: Onboarding
    ) -> list[Reply]: ...


class DeliveryStore(Protocol):
    async def record(self, receipt: Receipt) -> Receipt | TurnError: ...


class TextRuntime:
    def __init__(
        self,
        turns: TurnService,
        context: ContextService,
        model: Model,
        timeout: float,
        onboarding: OnboardingStore,
        deliveries: DeliveryStore,
    ) -> None:
        self.turns = turns
        self.context = context
        self.model = model
        self.timeout = timeout
        self.onboarding = onboarding
        self._deliveries = deliveries

    async def acknowledge(self, receipt: Receipt) -> Receipt | TurnError:
        return await self._deliveries.record(receipt)

    async def lookup(self, student_id: StudentID, request_id: RequestID) -> Result:
        return await self.turns.lookup(student_id, request_id)

    async def run(self, turn: Turn, correlation_id: str) -> Result:
        admission = await self.turns.admit(turn)
        if not isinstance(admission, Claim):
            return admission

        try:
            deadline = asyncio.get_running_loop().time() + self.timeout
            owner = asyncio.current_task()
            if owner is None:
                raise RuntimeError("Text turn requires a running task")
            async with asyncio.timeout_at(deadline):
                workflow = Onboarding(
                    self.context.core,
                    self.onboarding,
                    Scope(turn.student_id, correlation_id, deadline, owner),
                    admission,
                )
                try:
                    await workflow.reconcile()
                    context = await self.context.load(turn.student_id, correlation_id)
                    booking = await workflow.restore_trial()
                    if booking is None:
                        replies = await self.model.generate(
                            context, turn.input, workflow
                        )
                        await workflow.discard_missing_trial()
                    else:
                        replies = [Reply(booking)]
                finally:
                    await workflow.release()
                return await self.turns.complete(
                    admission,
                    replies,
                    final_workflow_id=workflow.final_workflow_id,
                    trial_lesson_id=workflow.trial_lesson_id,
                )
        except (asyncio.CancelledError, Exception) as exc:
            try:
                await self.turns.fail(admission)
            except Exception as cleanup_error:
                logger.error("Turn cleanup failed (%s)", type(cleanup_error).__name__)
            if isinstance(exc, TimeoutError):
                return TurnError.TIMEOUT
            if isinstance(exc, ConnectionError):
                return TurnError.UNAVAILABLE
            raise
