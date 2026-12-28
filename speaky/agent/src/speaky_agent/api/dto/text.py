from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from speaky_agent.domain.ids import MessageID, RequestID, StudentID, UpdateID
from speaky_agent.domain.turn import Batch, Completed, Message, Start, Turn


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


class TurnRequest(RequestDTO):
    request_id: str
    student_id: str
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
    workflow_instance_id: None = None
    final_message_id: None = None

    @classmethod
    def from_domain(
        cls, result: Completed, *, request_id: str, student_id: str
    ) -> "CompletedResponse":
        return cls(
            request_id=request_id,
            student_id=student_id,
            turn_id=result.turn_id,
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
