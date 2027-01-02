from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from .ids import StudentID


class VoiceConflict(Exception):
    def __init__(self, code: str = "STALE_VOICE_SESSION"):
        self.code = code


@dataclass(frozen=True)
class Prepare:
    request_id: str
    student_id: StudentID
    lesson_id: str
    type: Literal["trial", "regular"]
    intent: Literal["join", "resume"]
    connection_epoch: int


@dataclass(frozen=True)
class Control:
    operation_id: str
    lesson_id: str
    connection_epoch: int
    action: Literal["permit_start", "permit_resume", "reset"]
    recovery_deadline: datetime | None = None


@dataclass(frozen=True)
class Stop:
    operation_id: str
    lesson_id: str
    reason: Literal["user_end", "reconnect_timeout", "startup_failure", "hard_cap"]


@dataclass(frozen=True)
class Binding:
    voice_session_id: UUID
    connection_epoch: int

    @property
    def room_name(self) -> str:
        return f"speaky_{self.voice_session_id}"

    @property
    def participant_identity(self) -> str:
        return f"participant-{self.voice_session_id}"


@dataclass(frozen=True)
class Reservation:
    binding: Binding
    conversation_id: UUID
    workflow_instance_id: UUID


@dataclass(frozen=True)
class VoiceJob:
    binding: Binding
    student: StudentID
    lesson_id: str
    conversation_id: UUID
    trace: str
    execution_epoch: int
    startup_deadline: datetime
    lesson_type: str = "trial"


@dataclass(frozen=True)
class Session:
    voice_session_id: UUID
    lesson_id: str
    conversation_id: UUID
    connection_epoch: int
    agent_ready: bool
    status: str
    termination_reason: str | None
    elapsed_ms: int
    as_of: datetime | None
    started_at: datetime | None
    permitted: bool
    recovery_deadline: datetime | None


@dataclass(frozen=True)
class VoiceMessage:
    message_id: str
    role: str
    text: str
    interrupted: bool
    occurred_at: datetime


@dataclass(frozen=True)
class VoiceHistory:
    job: VoiceJob
    reason: str
    messages: tuple[VoiceMessage, ...]


@dataclass(frozen=True)
class VoiceResult:
    session_id: UUID
    student: StudentID
    trace: str
    lesson_id: str
    conversation_id: UUID
    termination_reason: str
    duration_seconds: int
    started: bool
