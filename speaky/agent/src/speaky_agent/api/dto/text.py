from dataclasses import dataclass
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from speaky_agent.domain.delivery import Outcome, Receipt
from speaky_agent.domain.ids import (
    DeliveryID,
    MessageID,
    RequestID,
    StudentID,
    UpdateID,
    WorkflowID,
)
from speaky_agent.domain.turn import Batch, Completed, Message, Start, Turn


@dataclass(frozen=True)
class RequestContext:
    request_id: RequestID
    student: StudentID
    trace: str


class Envelope(BaseModel):
    request_id: str


class RequestDTO(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_min_length=1)


class StartRequest(RequestDTO):
    type: Literal["start"]
    update_id: str
    message_id: str


class MessageRequest(RequestDTO):
    update_id: str
    message_id: str
    text: str


class BatchRequest(RequestDTO):
    type: Literal["batch"]
    messages: tuple[MessageRequest, ...] = Field(min_length=1)


class StudentRequest(RequestDTO):
    request_id: str
    student_id: str


class TurnRequest(StudentRequest):
    input: StartRequest | BatchRequest = Field(discriminator="type")

    def to_domain(self) -> Turn:
        if isinstance(self.input, StartRequest):
            incoming = Start(
                update_id=UpdateID(self.input.update_id),
                message_id=MessageID(self.input.message_id),
            )
        else:
            incoming = Batch(
                messages=tuple(
                    Message(
                        update_id=UpdateID(m.update_id),
                        message_id=MessageID(m.message_id),
                        text=m.text,
                    )
                    for m in self.input.messages
                )
            )
        return Turn(
            request_id=RequestID(self.request_id),
            student_id=StudentID(self.student_id),
            input=incoming,
        )


class RunningResponse(BaseModel):
    request_id: str
    student_id: str
    status: Literal["running"] = "running"


class OutputResponse(BaseModel):
    message_id: str
    text: str


class CompletedResponse(BaseModel):
    request_id: str
    student_id: str
    turn_id: UUID
    messages: tuple[OutputResponse, ...]
    status: Literal["completed"] = "completed"
    workflow_instance_id: str | None
    final_message_id: str | None
    trial_lesson_id: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @classmethod
    def from_domain(
        cls, result: Completed, *, request_id: str, student_id: str
    ) -> "CompletedResponse":
        final = next(
            (m for m in result.messages if m.workflow_instance_id is not None), None
        )
        return cls(
            workflow_instance_id=final.workflow_instance_id if final else None,
            final_message_id=final.message_id if final else None,
            request_id=request_id,
            student_id=student_id,
            turn_id=result.turn_id,
            trial_lesson_id=result.trial_lesson_id,
            messages=tuple(
                OutputResponse(message_id=MessageID(m.message_id), text=m.text)
                for m in result.messages
            ),
        )


class ErrorDetail(BaseModel):
    code: str
    message: str
    retryable: bool


class ErrorResponse(BaseModel):
    request_id: str
    correlation_id: str
    error: ErrorDetail


class DeliveryRequest(StudentRequest):
    turn_id: str
    message_id: MessageID
    delivery_id: DeliveryID
    outcome: Outcome
    external_message_id: str | None
    workflow_instance_id: WorkflowID | None
    final_message_id: MessageID | None

    @model_validator(mode="after")
    def check_binding(self) -> Self:
        if (self.workflow_instance_id is None) != (self.final_message_id is None):
            raise ValueError("Both final binding fields are required together")
        return self

    def to_domain(self) -> Receipt:
        return Receipt(
            request_id=RequestID(self.request_id),
            student_id=StudentID(self.student_id),
            turn_id=self.turn_id,
            message_id=self.message_id,
            delivery_id=self.delivery_id,
            outcome=self.outcome,
            external_message_id=self.external_message_id,
            workflow_instance_id=self.workflow_instance_id,
        )


class DeliveryResponse(BaseModel):
    delivery_id: DeliveryID
    message_id: MessageID
    status: Literal["completed"] = "completed"
