from dataclasses import dataclass
from enum import Enum, auto
from uuid import UUID


@dataclass(frozen=True)
class Start:
    update_id: str
    message_id: str


@dataclass(frozen=True)
class Message:
    update_id: str
    message_id: str
    text: str


@dataclass(frozen=True)
class Batch:
    messages: tuple[Message, ...]

    def __post_init__(self) -> None:
        if not self.messages:
            raise ValueError("A batch requires at least one message")


@dataclass(frozen=True)
class Turn:
    request_id: str
    student_id: str
    input: Start | Batch


@dataclass(frozen=True)
class Output:
    message_id: str
    text: str

    def __post_init__(self) -> None:
        if not self.message_id or not self.text:
            raise ValueError("A reply requires an ID and text")


@dataclass(frozen=True)
class Completed:
    turn_id: UUID
    messages: tuple[Output, ...]

    def __post_init__(self) -> None:
        if not self.messages:
            raise ValueError("A completed turn requires at least one reply")


@dataclass(frozen=True)
class Claim:
    turn_id: UUID
    owner: UUID


class TurnState(Enum):
    RUNNING = auto()
    FAILED = auto()


class TurnError(Enum):
    FORBIDDEN = auto()
    BUSY = auto()
    CONFLICT = auto()
    MISSING = auto()
    UNAVAILABLE = auto()
    TIMEOUT = auto()


type Result = Completed | TurnState | TurnError
