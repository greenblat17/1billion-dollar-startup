from typing import Literal

from pydantic import BaseModel, ConfigDict

from speaky_agent.domain.profile import Observation, SelfAssessment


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
