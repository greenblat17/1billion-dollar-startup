from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, field_validator, model_validator

from .text import RequestDTO, StudentRequest

Epoch = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]


class PrepareRequest(StudentRequest):
    lesson_id: str
    type: Literal["trial", "regular"]
    intent: Literal["join", "resume"]
    connection_epoch: Epoch


class StopRequest(RequestDTO):
    operation_id: str
    lesson_id: str
    reason: Literal["user_end", "reconnect_timeout", "startup_failure", "hard_cap"]


class ControlRequest(RequestDTO):
    operation_id: str
    lesson_id: str
    connection_epoch: Epoch
    action: Literal["reset", "permit_start", "permit_resume"]
    recovery_deadline: AwareDatetime | None = None

    @field_validator("recovery_deadline", mode="before")
    @classmethod
    def utc(cls, value: object) -> str:
        if not isinstance(value, str) or not value.endswith("Z"):
            raise ValueError("Expected UTC")
        return value

    @model_validator(mode="after")
    def check_deadline(self) -> Self:
        if (self.action == "reset") != (self.recovery_deadline is not None):
            raise ValueError("Only reset requires a deadline")
        return self
