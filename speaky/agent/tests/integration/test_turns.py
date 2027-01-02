import asyncio
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from fastapi.testclient import TestClient

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.ids import MessageID, RequestID, StudentID, UpdateID
from speaky_agent.domain.profile import Profile
from speaky_agent.domain.turn import Batch, Completed, Message, Turn
from speaky_agent.main import create_app

from .helpers import (
    ACK,
    HEADERS,
    MESSAGES,
    URL,
    Controlled,
    accepted,
    batch,
    client,
    controlled_runtime,
    outputs,
)


def test_admission_order_and_isolation(database: str, db: psycopg.Connection) -> None:
    adapter = Controlled()
    api = client(database, adapter)
    assert (
        api.post(
            URL, json=batch("A1"), headers={"Authorization": "Bearer wrong"}
        ).status_code
        == 401
    )
    assert api.post(URL, json=batch("A1", "B")).status_code == 403
    assert api.get(URL + "/A1").status_code == 404
    invalid = api.post(URL, json={"request_id": "bad", "student_id": "A"})
    assert invalid.status_code == 400 and invalid.json()["request_id"] == "bad"
    repeated = batch("duplicate")
    repeated["input"]["messages"] = [MESSAGES[0], MESSAGES[0]]
    assert api.post(URL, json=repeated).status_code == 422
    assert not adapter.calls
    adapter.release.clear()
    with ThreadPoolExecutor() as pool:
        running = pool.submit(api.post, URL, json=batch("A1"))
        try:
            assert adapter.entered.wait(10)
            assert db.execute(
                "SELECT update_id,message_id,body FROM agent.messages ORDER BY sequence_no"
            ).fetchall() == [("11", "21", "I want"), ("12", "22", "to learn")]
            assert not db.execute(
                "SELECT 1 FROM pg_stat_activity WHERE usename='agent' AND pid<>pg_backend_pid() AND xact_start IS NOT NULL"
            ).fetchall()
            assert api.post(URL, json=batch("A1")).status_code == 202
            assert api.get(URL + "/A1").status_code == 202
            busy = api.post(URL, json=batch("A2"))
            assert (
                busy.status_code == 409
                and busy.json()["error"]["code"] == "TURN_IN_PROGRESS"
            )
            other = api.post(URL, json=batch("B1", "B"), headers={"X-Student-ID": "B"})
            assert other.status_code == 200
            assert adapter.calls == [(Profile("A1", "A"), []), (Profile("A1", "B"), [])]
        finally:
            adapter.release.set()
        first = running.result()
    assert first.status_code == 200 and first.json()["messages"] == outputs(db, "A1")
    for index in (1, 0):
        assert api.post(ACK, json=accepted(first.json(), index)).status_code == 200
    adapter.level = "B1"
    assert api.post(URL, json=batch("A2")).status_code == 200
    row = db.execute(
        "SELECT received_at FROM agent.text_turns WHERE request_id='A1'"
    ).fetchone()
    assert row and row[0] is not None
    assert adapter.calls[-1] == (
        Profile("B1", "A"),
        [
            HistoryItem("user", "I want", row[0]),
            HistoryItem("user", "to learn", row[0]),
            HistoryItem("assistant", "first"),
            HistoryItem("assistant", "second"),
        ],
    )
    assert adapter.closed == 3


@pytest.mark.parametrize(
    ("fault", "status"), [("core", 503), ("model", 500), ("rollback", 500)]
)
def test_failures(
    database: str,
    db: psycopg.Connection,
    fault: str,
    status: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter = Controlled()
    api = client(database, adapter)
    adapter.down = fault == "core"
    adapter.fail = fault == "model"
    if fault == "rollback":
        db.execute(
            "ALTER TABLE agent.messages ADD CONSTRAINT inject CHECK(body <> 'second')"
        )
    try:
        response = api.post(URL, json=batch("fail"))
        assert response.status_code == status
        if fault == "model":
            assert "RuntimeError" in caplog.text
            assert "Controlled.generate:" in caplog.text
            assert "model error" not in caplog.text + response.text
            assert "test-core" not in caplog.text + response.text
        if fault == "rollback":
            assert "CheckViolation" in caplog.text
            assert "PostgresTurnRepository.complete:" in caplog.text
        assert response.json()["error"]["code"] == (
            "SERVICE_UNAVAILABLE" if status == 503 else "INTERNAL_ERROR"
        )
        assert db.execute("SELECT status,owner FROM agent.text_turns").fetchall() == [
            ("failed", None)
        ]
        assert not outputs(db, "fail")
        assert adapter.closed == len(adapter.calls) == (0 if adapter.down else 1)
    finally:
        if fault == "rollback":
            db.execute("ALTER TABLE agent.messages DROP CONSTRAINT inject")
    adapter.down = adapter.fail = False
    assert api.post(URL, json=batch("next")).status_code == 200
    assert adapter.calls[-1][1] == []


def test_runtime_without_http_or_sdk(database: str, db: psycopg.Connection) -> None:
    adapter = Controlled()
    runtime = controlled_runtime(database, adapter)
    turn = Turn(
        request_id=RequestID("plain"),
        student_id=StudentID("A"),
        input=Batch(
            messages=tuple(
                Message(
                    UpdateID(item["update_id"]),
                    MessageID(item["message_id"]),
                    item["text"],
                )
                for item in MESSAGES
            )
        ),
    )
    result = asyncio.run(runtime.run(turn, "trace"))
    assert isinstance(result, Completed)
    assert db.execute(
        "SELECT input FROM agent.text_turns WHERE request_id='plain'"
    ).fetchone() == ({"type": "batch", "messages": MESSAGES},)
    assert asyncio.run(runtime.run(turn, "trace")) == result
    assert adapter.closed == 1
    assert outputs(db, "plain") == [
        {"message_id": m.message_id, "text": m.text} for m in result.messages
    ]


def test_text_lifespan_and_start(db: psycopg.Connection, text_env: None) -> None:
    adapter = Controlled()
    app = create_app(core=adapter, model=adapter)
    with TestClient(app, base_url="https://agent", headers=HEADERS) as api:
        assert app.state.text is not None
        start = {
            "request_id": "start",
            "student_id": "A",
            "input": {"type": "start", "update_id": "10", "message_id": "20"},
        }
        response = api.post(URL, json=start)
        assert response.status_code == 200
        assert db.execute(
            "SELECT input FROM agent.text_turns WHERE request_id='start'"
        ).fetchone() == (start["input"],)
        assert api.post(URL, json=start).json() == response.json()
        assert adapter.closed == 1
        assert db.execute(
            "SELECT body FROM agent.messages WHERE role='user'"
        ).fetchall() == [("/start",)]
    assert app.state.text is None


def test_encoded_request_id(database: str, db: psycopg.Connection) -> None:
    adapter = Controlled()
    api = client(database, adapter)
    request = batch("abc/1")
    original = api.post(URL, json=request)
    assert original.status_code == 200
    path = URL + "/abc%2F1"
    lookup = api.get(path)
    assert lookup.status_code == 200
    assert lookup.json() == original.json() == api.post(URL, json=request).json()
    foreign = api.get(path, headers={"X-Student-ID": "B"})
    assert foreign.status_code == 403 and foreign.json()["error"]["code"] == "FORBIDDEN"
    assert "messages" not in foreign.json()
    assert len(adapter.calls) == 1


def test_cancelled_turn_releases_student(database: str, db: psycopg.Connection) -> None:
    adapter = Controlled()
    adapter.release.clear()
    runtime = controlled_runtime(database, adapter)
    turn = Turn(
        request_id=RequestID("cancelled"),
        student_id=StudentID("A"),
        input=Batch(
            messages=tuple(
                Message(
                    UpdateID(item["update_id"]),
                    MessageID(item["message_id"]),
                    item["text"],
                )
                for item in MESSAGES
            )
        ),
    )

    async def cancel_generation() -> None:
        task = asyncio.create_task(runtime.run(turn, "trace"))
        try:
            assert await asyncio.to_thread(adapter.entered.wait, 10)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            adapter.release.set()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(cancel_generation())
    assert db.execute("SELECT status,owner FROM agent.text_turns").fetchall() == [
        ("failed", None)
    ]
    assert not outputs(db, "cancelled")
    assert client(database, adapter).post(URL, json=batch("next")).status_code == 200
