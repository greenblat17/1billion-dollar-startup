from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from speaky_agent.domain.onboarding import WriteFailed
from speaky_agent.domain.profile import Observation, SelfAssessment
from speaky_agent.domain.trial import Lesson, Rejection, Schedule


class CoreDTO(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_min_length=1)


class Goal(CoreDTO):
    goal_id: str
    category_id: str
    original_text: str


class Context(CoreDTO):
    student_id: str
    current_cefr: Literal["A1", "A2", "B1", "B2", "C1"] | None
    goal: Goal | None


class Operation(CoreDTO):
    operation_id: str
    student_id: str
    status: Literal["completed"]


class GoalSaved(Operation):
    goal: Goal


class Running(CoreDTO):
    operation_id: str
    student_id: str
    status: Literal["running"]


class MissingOperation(CoreDTO):
    code: Literal["NOT_FOUND"]
    message: str
    retryable: Literal[False]


class NotFound(CoreDTO):
    request_id: str
    correlation_id: str
    error: MissingOperation


class StudentProfile(CoreDTO):
    self_reported_cefr: SelfAssessment | None
    self_reported_skills: tuple[Observation, ...]
    experience: str | None = None
    preferred_address: str | None = None
    desired_result: str | None = None
    deadline: str | None = None
    availability: str | None = None


class Snapshot(CoreDTO):
    context: Context
    profile: StudentProfile


class ProfileSaved(Operation):
    profile: StudentProfile


class TrialLesson(CoreDTO):
    lesson_id: str
    lesson_type: Literal["trial"]
    status: Literal["scheduled", "in_progress"]
    starts_at: AwareDatetime
    timezone: str
    duration_minutes: Annotated[int, Field(strict=True, gt=0)]

    def domain(self) -> Lesson:
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise WriteFailed from None
        return Lesson(
            self.lesson_id,
            Schedule(self.starts_at, self.timezone, self.duration_minutes),
            self.status,
        )


class CurrentTrial(CoreDTO):
    student_id: str
    lesson: TrialLesson


class TrialSaved(Operation):
    lesson: TrialLesson


class RejectionDetail(CoreDTO):
    code: Rejection
    message: str
    retryable: Literal[False]


class TrialRejected(CoreDTO):
    request_id: str
    correlation_id: str
    error: RejectionDetail


class VoiceAck(CoreDTO):
    operation_id: str


class StartAck(VoiceAck):
    voice_session_id: str
    connection_epoch: Annotated[int, Field(gt=0, strict=True)]
    started_at: AwareDatetime

    @field_validator("started_at", mode="before")
    @classmethod
    def utc(cls, value: object) -> str:
        if not isinstance(value, str) or not value.endswith("Z"):
            raise ValueError("Expected UTC")
        return value


class ResultAck(CoreDTO):
    result_id: str
