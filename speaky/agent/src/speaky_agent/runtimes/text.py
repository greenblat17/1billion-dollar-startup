import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.profile import Profile
from speaky_agent.domain.turn import (
    Batch,
    Claim,
    Result,
    Start,
    Turn,
    TurnError,
)
from speaky_agent.services.context import ContextService
from speaky_agent.services.turn import TurnService


class Model(Protocol):
    async def generate(
        self, profile: Profile, history: Sequence[HistoryItem], incoming: Start | Batch
    ) -> list[str]: ...


@dataclass(frozen=True)
class TextRuntime:
    turns: TurnService
    context: ContextService
    model: Model
    timeout: float

    async def lookup(self, student_id: str, request_id: str) -> Result:
        return await self.turns.lookup(student_id, request_id)

    async def run(self, turn: Turn, correlation_id: str) -> Result:
        admission = await self.turns.admit(turn)
        if not isinstance(admission, Claim):
            return admission

        try:
            async with asyncio.timeout(self.timeout):
                profile, history = await self.context.load(
                    turn.student_id, correlation_id
                )
                texts = await self.model.generate(profile, history, turn.input)
                return await self.turns.complete(admission, texts)
        except (asyncio.CancelledError, Exception) as exc:
            await self.turns.fail(admission)
            if isinstance(exc, TimeoutError):
                return TurnError.TIMEOUT
            if isinstance(exc, ConnectionError):
                return TurnError.UNAVAILABLE
            raise
