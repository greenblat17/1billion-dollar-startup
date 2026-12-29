import asyncio
import json
import multiprocessing
from multiprocessing.connection import Connection

import psycopg
import pytest
from fastapi.testclient import TestClient
from starlette.types import Message as ASGIMessage
from starlette.types import Receive, Scope, Send

from speaky_agent.domain.ids import MessageID
from speaky_agent.domain.profile import StudentContext
from speaky_agent.domain.turn import Batch, Claim, Completed, Output, Start
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.turn import PostgresTurnRepository
from speaky_agent.main import create_app
from speaky_agent.services.onboarding import Onboarding

from .helpers import (
    HEADERS,
    MESSAGES,
    URL,
    Controlled,
    batch,
    client,
    controlled_app,
    controlled_runtime,
    outputs,
)


def interrupted_request(database: str, stage: str, pipe: Connection) -> None:
    class Paused(Controlled):
        async def generate(
            self,
            context: StudentContext,
            incoming: Start | Batch,
            onboarding: Onboarding,
        ) -> list[str]:
            pipe.send("model")
            if stage == "running":
                await asyncio.Event().wait()
            return await super().generate(context, incoming, onboarding)

    async def lose_response(scope: Scope, receive: Receive, send: Send) -> None:
        async def intercept(message: ASGIMessage) -> None:
            if message["type"] == "http.response.body":
                pipe.send(json.loads(message["body"]))
                await asyncio.Event().wait()

        await app(scope, receive, intercept)

    adapter = Paused()
    app = controlled_app(controlled_runtime(database, adapter), database)
    with TestClient(app):
        TestClient(lose_response, base_url="https://agent", headers=HEADERS).post(
            URL, json=batch("lost")
        )


@pytest.mark.parametrize("stage", ["running", "expired", "completed"])
def test_crash_and_restart(
    database: str, db: psycopg.Connection, stage: str, text_env: None
) -> None:
    ctx = multiprocessing.get_context("spawn")
    reader, writer = ctx.Pipe(duplex=False)
    worker = ctx.Process(
        target=interrupted_request,
        args=(database, "running" if stage == "expired" else stage, writer),
    )
    worker.start()
    writer.close()
    adapter = Controlled()
    store = PostgresTurnRepository(Database(database, 5), 60)
    original = None
    try:
        assert reader.poll(30) and reader.recv() == "model"
        if stage == "completed":
            assert reader.poll(15)
            original = reader.recv()
            assert original["messages"] == outputs(db, "lost")
            assert [item["text"] for item in original["messages"]] == [
                "first",
                "second",
            ]
        row = db.execute(
            "SELECT id,owner,status,received_at FROM agent.text_turns WHERE request_id='lost'"
        ).fetchone()
        assert row and row[2] == ("running" if stage == "expired" else stage)
        claim = Claim(row[0], row[1], row[3])
        if stage != "completed":
            if stage == "expired":
                db.execute(
                    "UPDATE agent.text_turns SET expires_at=clock_timestamp()-interval '1 second'"
                )
            else:
                assert db.execute(
                    "SELECT expires_at > clock_timestamp() FROM agent.text_turns"
                ).fetchone() == (True,)
            with (
                pytest.raises(RuntimeError, match="Another text Agent"),
                TestClient(create_app()),
            ):
                pytest.fail("A concurrent Agent started")
            api = client(database, adapter)
            assert api.post(URL, json=batch("lost")).status_code == 202
            assert api.post(URL, json=batch("next")).status_code == 409
            assert not adapter.calls and worker.is_alive()
    finally:
        worker.kill()
        worker.join(timeout=10)
        reader.close()
    assert worker.exitcode is not None and worker.exitcode < 0
    for _ in range(2):
        with TestClient(
            create_app(), base_url="https://agent", headers=HEADERS
        ) as restarted:
            recovered = restarted.get(URL + "/lost")
            if stage == "completed":
                assert recovered.status_code == 200 and recovered.json() == original
            else:
                assert recovered.status_code == 500
                assert not recovered.json()["error"]["retryable"]
    api = client(database, adapter)
    if stage != "completed":
        assert db.execute("SELECT status, owner FROM agent.text_turns").fetchall() == [
            ("failed", None)
        ]
        with pytest.raises(RuntimeError, match="ownership"):
            asyncio.run(
                store.complete(
                    claim,
                    Completed(
                        turn_id=claim.turn_id,
                        messages=(Output(message_id=MessageID("late"), text="late"),),
                    ),
                )
            )
        assert not outputs(db, "lost")
        assert api.post(URL, json=batch("lost")).status_code == 500
        failed = api.get(URL + "/lost")
        assert failed.status_code == 500 and not failed.json()["error"]["retryable"]
        assert not adapter.calls
        assert api.post(URL, json=batch("next")).status_code == 200
        assert len(adapter.calls) == 1
    else:
        assert original and api.get(URL + "/lost").json() == original
        assert (
            api.post(
                URL, json=batch("lost"), headers={"X-Correlation-ID": "new"}
            ).json()
            == original
        )
        for items in (
            MESSAGES[::-1],
            [MESSAGES[0], MESSAGES[1] | {"text": "to learn "}],
        ):
            changed = batch("lost")
            changed["input"]["messages"] = items
            conflict = api.post(URL, json=changed)
            assert (
                conflict.status_code == 409
                and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
            )
        assert api.get(URL + "/lost", headers={"X-Student-ID": "B"}).status_code == 403
        assert (
            api.post(
                URL, json=batch("lost", "B"), headers={"X-Student-ID": "B"}
            ).status_code
            == 403
        )
        assert api.get(URL + "/lost").json() == original
        assert outputs(db, "lost") == original["messages"]
        assert db.execute("SELECT COUNT(*) FROM agent.messages").fetchall() == [(4,)]
        assert not adapter.calls
