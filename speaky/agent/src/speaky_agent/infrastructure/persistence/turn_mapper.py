from collections.abc import Iterable
from uuid import UUID

from speaky_agent.domain.ids import MessageID, WorkflowID
from speaky_agent.domain.turn import Batch, Completed, Output, Start


def stored_input(incoming: Start | Batch) -> dict[str, object]:
    if isinstance(incoming, Start):
        return {
            "type": "start",
            "update_id": incoming.update_id,
            "message_id": incoming.message_id,
        }
    return {
        "type": "batch",
        "messages": [
            {
                "update_id": item.update_id,
                "message_id": item.message_id,
                "text": item.text,
            }
            for item in incoming.messages
        ],
    }


def completed_turn(
    turn_id: UUID,
    rows: Iterable[tuple[str, str, WorkflowID | None]],
    trial_lesson_id: str | None,
) -> Completed:
    return Completed(
        turn_id=turn_id,
        trial_lesson_id=trial_lesson_id,
        messages=tuple(
            Output(message_id=MessageID(i), text=t, workflow_instance_id=workflow)
            for i, t, workflow in rows
        ),
    )
