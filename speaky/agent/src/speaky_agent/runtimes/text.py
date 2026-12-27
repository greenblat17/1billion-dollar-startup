import asyncio
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class Value(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_min_length=1)


class Start(Value):
    type: Literal["start"]
    update_id: str
    message_id: str


class Message(Value):
    update_id: str
    message_id: str
    text: str


class Batch(Value):
    type: Literal["batch"]
    messages: tuple[Message, ...] = Field(min_length=1)


class Turn(Value):
    request_id: str
    student_id: str
    input: Start | Batch = Field(discriminator="type")


class Output(Value):
    message_id: str
    text: str


class Completed(Value):
    turn_id: UUID
    messages: tuple[Output, ...] = Field(min_length=1)


@dataclass(frozen=True)
class Claim:
    turn_id: UUID
    owner: UUID


class Outcome(StrEnum):
    RUNNING = "running"
    CLOSED = "failed"
    FORBIDDEN = "FORBIDDEN"
    BUSY = "TURN_IN_PROGRESS"
    CONFLICT = "IDEMPOTENCY_CONFLICT"
    MISSING = "NOT_FOUND"
    FAILED = "INTERNAL_ERROR"
    UNAVAILABLE = "SERVICE_UNAVAILABLE"
    TIMEOUT = "UPSTREAM_TIMEOUT"


type Result = Completed | Outcome


@dataclass(frozen=True)
class Profile:
    level: str | None
    goal: str | None


@dataclass(frozen=True)
class HistoryItem:
    role: Literal["user", "assistant"]
    text: str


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
        self, profile: Profile, history: list[HistoryItem], incoming: Start | Batch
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
        except asyncio.CancelledError:
            await self.store.fail(claim)
            raise
        except TimeoutError:
            error = Outcome.TIMEOUT
        except ConnectionError:
            error = Outcome.UNAVAILABLE
        except Exception:
            error = Outcome.FAILED
        await self.store.fail(claim)
        return error
