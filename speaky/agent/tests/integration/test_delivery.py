import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg

from speaky_agent.api.dto.text import TurnRequest
from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.ids import WorkflowID
from speaky_agent.domain.turn import Claim, Reply
from speaky_agent.services.turn import TurnService

from .helpers import ACK, URL, Controlled, accepted, batch, client, controlled_runtime


def test_receipt_identity_and_restart(database: str, db: psycopg.Connection) -> None:
    model = Controlled()
    api = client(database, model)
    turn = api.post(URL, json=batch("original")).json()
    first, second = accepted(turn), accepted(turn, 1)
    assert (
        api.post(ACK, json=first, headers={"Authorization": "Bearer bad"}).status_code
        == 401
    )
    assert api.post(ACK, json=first, headers={"X-Student-ID": "B"}).status_code == 403
    assert (
        api.post(
            ACK, json=first | {"student_id": "B"}, headers={"X-Student-ID": "B"}
        ).status_code
        == 403
    )
    for change in (
        {"request_id": "other"},
        {"turn_id": "other"},
        {"workflow_instance_id": "forged", "final_message_id": first["message_id"]},
    ):
        assert api.post(ACK, json=first | change).status_code == 403
    assert api.post(ACK, json=first | {"message_id": "21"}).status_code == 404
    for change in (
        {"external_message_id": None},
        {"outcome": "unknown"},
        {"outcome": "read"},
        {"final_message_id": first["message_id"]},
        {"unexpected": "field"},
    ):
        assert api.post(ACK, json=first | change).status_code == 400
    assert not db.execute(
        "SELECT 1 FROM agent.messages WHERE delivery_id IS NOT NULL"
    ).fetchall()

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(api.post, ACK, json=first) for _ in range(2)]
        results = [request.result() for request in requests]
    api = client(database, model)
    results.append(api.post(ACK, json=first, headers={"X-Correlation-ID": "retry"}))
    for result in results:
        assert result.status_code == 200 and result.json() == {
            "delivery_id": first["delivery_id"],
            "message_id": first["message_id"],
            "status": "completed",
        }
    for conflict in (
        first | {"external_message_id": "different"},
        first | {"delivery_id": "other"},
        first | {"outcome": "unknown", "external_message_id": None},
        second | {"delivery_id": first["delivery_id"]},
    ):
        error = api.post(ACK, json=conflict)
        assert (
            error.status_code == 409
            and error.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
        )
    assert api.get(URL + "/original").json() == turn
    assert len(model.calls) == 1
    assert api.post(URL, json=batch("next")).status_code == 200
    row = db.execute(
        "SELECT received_at FROM agent.text_turns WHERE request_id='original'"
    ).fetchone()
    assert row and row[0] is not None
    assert model.calls[-1][1] == [
        HistoryItem("user", "I want", row[0]),
        HistoryItem("user", "to learn", row[0]),
        HistoryItem("assistant", "first", delivery_complete=False),
    ]


async def save_final(turns: TurnService, key: str) -> None:
    turn = TurnRequest.model_validate(batch(key)).to_domain()
    claim = await turns.admit(turn)
    assert isinstance(claim, Claim)
    await turns.complete(
        claim,
        [Reply("ordinary-" + key), Reply("final-" + key)],
        final_workflow_id=WorkflowID("workflow-" + key),
    )


def test_late_acceptance_is_scoped_to_the_saved_final_reply(
    database: str, db: psycopg.Connection
) -> None:
    model = Controlled()
    turns = controlled_runtime(database, model).turns
    api = client(database, model)

    def workflow(key: str) -> dict[str, Any]:
        asyncio.run(save_final(turns, key))
        turn = api.get(URL + "/" + key).json()
        assert turn["workflow_instance_id"] == "workflow-" + key
        assert turn["final_message_id"] == turn["messages"][1]["message_id"]
        assert api.post(URL, json=batch(key)).json() == turn
        return turn

    def completions() -> list[tuple[Any, ...]]:
        return db.execute("""SELECT workflow_instance_id, workflow_completed_at FROM agent.messages
                             WHERE workflow_completed_at IS NOT NULL""").fetchall()

    first = workflow("one")
    late = accepted(first, 1)
    unknown = late | {"outcome": "unknown", "external_message_id": None}
    assert api.post(ACK, json=unknown).status_code == 200
    second = workflow("two")
    refused = accepted(second, 1)
    failed = refused | {"outcome": "failed", "external_message_id": None}
    assert api.post(ACK, json=failed).status_code == 200
    assert api.post(ACK, json=refused).status_code == 409
    assert api.post(ACK, json=accepted(first)).status_code == 200
    assert not completions()
    assert api.post(URL, json=batch("before")).status_code == 200
    assert [
        item
        for item in model.calls[-1][1]
        if isinstance(item, HistoryItem) and item.role == "assistant"
    ] == [HistoryItem("assistant", "ordinary-one", delivery_complete=False)]

    api = client(database, model)
    for change in (
        {"workflow_instance_id": second["workflow_instance_id"]},
        {"final_message_id": second["final_message_id"]},
        {"message_id": first["messages"][0]["message_id"]},
        {"workflow_instance_id": None, "final_message_id": None},
    ):
        assert api.post(ACK, json=late | change).status_code == 403
    assert not completions()
    assert api.post(ACK, json=late).status_code == 200
    completed = completions()
    assert len(completed) == 1 and completed[0][0] == "workflow-one"
    for receipt in (unknown, late, failed):
        assert api.post(ACK, json=receipt).status_code == 200
    assert completions() == completed
    assert (
        db.execute("""SELECT workflow_instance_id, delivery_status, external_message_id
                         FROM agent.messages WHERE workflow_instance_id IS NOT NULL ORDER BY sequence_no""").fetchall()
        == [
            ("workflow-one", "accepted", late["external_message_id"]),
            ("workflow-two", "failed", None),
        ]
    )
    assert api.post(URL, json=batch("after")).status_code == 200
    assert [
        item
        for item in model.calls[-1][1]
        if isinstance(item, HistoryItem) and item.role == "assistant"
    ] == [
        HistoryItem("assistant", "ordinary-one"),
        HistoryItem("assistant", "final-one"),
    ]
