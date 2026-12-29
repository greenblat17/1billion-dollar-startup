from dataclasses import dataclass
from typing import Literal

from .ids import DeliveryID, MessageID, RequestID, StudentID, WorkflowID

type Outcome = Literal["accepted", "failed", "unknown"]


@dataclass(frozen=True)
class Receipt:
    request_id: RequestID
    student_id: StudentID
    turn_id: str
    message_id: MessageID
    delivery_id: DeliveryID
    outcome: Outcome
    external_message_id: str | None
    workflow_instance_id: WorkflowID | None

    def __post_init__(self) -> None:
        if (self.outcome == "accepted") != (self.external_message_id is not None):
            raise ValueError("Only Telegram acceptance requires an external ID")

    def transition(
        self,
        *,
        delivery_id: DeliveryID | None,
        status: Outcome | None,
        external_id: str | None,
        saw_unknown: bool,
    ) -> Literal["record", "repeat", "conflict"]:
        if delivery_id is None:
            return "record"
        if delivery_id != self.delivery_id:
            return "conflict"
        if status == self.outcome and external_id == self.external_message_id:
            return "repeat"
        if status == "unknown" and self.outcome == "accepted":
            return "record"
        if saw_unknown and self.outcome == "unknown":
            return "repeat"
        return "conflict"
