import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.profile import Profile
from speaky_agent.domain.turn import (
    Batch,
    Claim,
    Completed,
    Output,
    Result,
    Start,
    Turn,
    TurnError,
)


class Store(Protocol):
    async def admit(self, turn: Turn) -> Claim | Result: ...
    async def lookup(self, student_id: str, request_id: str) -> Result: ...
    async def history(self, student_id: str) -> list[HistoryItem]: ...
    async def complete(self, claim: Claim, result: Completed) -> None: ...
    async def fail(self, claim: Claim) -> None: ...


class Core(Protocol):
    async def context(self, student_id: str, correlation_id: str) -> Profile: ...


class Model(Protocol):
    async def generate(
        self, profile: Profile, history: Sequence[HistoryItem], incoming: Start | Batch
    ) -> list[str]: ...


@dataclass(frozen=True)
class TextRuntime:
    store: Store
    core: Core
    model: Model
    timeout: float

    async def lookup(self, student_id: str, request_id: str) -> Result:
        return await self.store.lookup(student_id, request_id)

    async def run(self, turn: Turn, correlation_id: str) -> Result:
        claim = await self.store.admit(turn)
        if not isinstance(claim, Claim):
            return claim

        try:
            async with asyncio.timeout(self.timeout):
                profile = await self.core.context(turn.student_id, correlation_id)
                history = await self.store.history(turn.student_id)
                texts = await self.model.generate(profile, history, turn.input)
                result = Completed(
                    turn_id=claim.turn_id,
                    messages=tuple(
                        Output(message_id=str(uuid4()), text=text) for text in texts
                    ),
                )
                await self.store.complete(claim, result)
                return result
        except (asyncio.CancelledError, Exception) as exc:
            await self.store.fail(claim)
            if isinstance(exc, TimeoutError):
                return TurnError.TIMEOUT
            if isinstance(exc, ConnectionError):
                return TurnError.UNAVAILABLE
            raise
