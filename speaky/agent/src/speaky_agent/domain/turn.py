from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from uuid import UUID, uuid4

from .ids import MessageID, RequestID, StudentID, UpdateID, WorkflowID
from .trial import Schedule


@dataclass(frozen=True)
class Start:
    update_id: UpdateID
    message_id: MessageID


@dataclass(frozen=True)
class Message:
    update_id: UpdateID
    message_id: MessageID
    text: str


class DuplicateMessage(ValueError):
    pass


@dataclass(frozen=True)
class Batch:
    messages: tuple[Message, ...]

    def __post_init__(self) -> None:
        if not self.messages:
            raise ValueError("A batch requires at least one message")
        if len(set(self.messages)) != len(self.messages):
            raise DuplicateMessage("A batch requires distinct messages")


@dataclass(frozen=True)
class Turn:
    request_id: RequestID
    student_id: StudentID
    input: Start | Batch

    @property
    def messages(self) -> tuple[Message, ...]:
        if isinstance(self.input, Batch):
            return self.input.messages
        return (Message(self.input.update_id, self.input.message_id, "/start"),)


@dataclass(frozen=True)
class Reply:
    text: str
    proposal: Schedule | None = None


@dataclass(frozen=True)
class Output:
    message_id: MessageID
    text: str
    workflow_instance_id: WorkflowID | None = None
    proposal: Schedule | None = None

    def __post_init__(self) -> None:
        if not self.message_id or not self.text:
            raise ValueError("A reply requires an ID and text")


@dataclass(frozen=True)
class Completed:
    turn_id: UUID
    messages: tuple[Output, ...]
    trial_lesson_id: str | None = None

    def __post_init__(self) -> None:
        if not self.messages:
            raise ValueError("A completed turn requires at least one reply")


@dataclass(frozen=True)
class Claim:
    turn_id: UUID
    owner: UUID
    received_at: datetime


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


def replay_decision(
    *, owner: StudentID, student: StudentID, matches_input: bool, status: str
) -> TurnState | TurnError | None:
    """Only a completed, authorized replay may load the saved replies."""
    if owner != student:
        return TurnError.FORBIDDEN
    if not matches_input:
        return TurnError.CONFLICT
    match status:
        case "running":
            return TurnState.RUNNING
        case "failed":
            return TurnState.FAILED
        case "completed":
            return None
        case _:
            raise ValueError("Unknown turn status")


def claim_turn(*, busy: bool, received_at: datetime) -> Claim | TurnError:
    if busy:
        return TurnError.BUSY
    return Claim(uuid4(), uuid4(), received_at)
