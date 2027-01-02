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


type TimingSource = Literal["audio_alignment", "vad", "stt_timestamps"]


@dataclass(frozen=True)
class ReliableTimings:
    source: TimingSource
    speech_ms: int
    pauses_ms: tuple[int, ...]
    kind: Literal["reliable_timings"] = "reliable_timings"

    def __post_init__(self) -> None:
        if any(
            type(ms) is not int or ms <= 0 for ms in (self.speech_ms, *self.pauses_ms)
        ):
            raise ValueError("Expected positive milliseconds")


@dataclass(frozen=True)
class UnknownEvidence:
    source: TimingSource | Literal["unknown", "original_audio"] = "unknown"
    reason: Literal["unavailable", "unreliable", "not_authorized"] = "unavailable"
    kind: Literal["unknown"] = "unknown"


type FluencyEvidence = ReliableTimings | UnknownEvidence


@dataclass(frozen=True)
class VoiceMessage:
    message_id: str
    role: Literal["user", "assistant"]
    text: str
    occurred_at: datetime | None
    interrupted: bool | None = None
    playout: Literal["delivered", "partial", "unknown"] = "unknown"
    stt: Literal["final", "partial", "unknown"] = "unknown"
    fluency_evidence: FluencyEvidence = UnknownEvidence()


@dataclass(frozen=True, kw_only=True)
class TranscriptItem(VoiceMessage):
    conversation_id: UUID
    sequence_no: int
    workflow_stage: str


@dataclass(frozen=True)
class VoiceHistory:
    conversation_id: UUID
    to_sequence_no: int
    transcript_complete: bool
    has_more: bool
    messages: tuple[TranscriptItem, ...]


@dataclass(frozen=True)
class VoiceResult:
    session_id: UUID
    student: StudentID
    trace: str
    lesson_id: str
    conversation_id: UUID
    termination_reason: str
    duration_seconds: int
    end_stage: str
    transcript_to_sequence_no: int
    transcript_complete: bool
    required_stages_completed: bool = False
    completed_stages: tuple[str, ...] = ()
    farewell_delivered: bool = False

    @property
    def workflow_status(self) -> Literal["aborted", "failed"]:
        return "aborted" if self.termination_reason == "user_end" else "failed"

    @property
    def result_id(self) -> str:
        return str(self.session_id)
