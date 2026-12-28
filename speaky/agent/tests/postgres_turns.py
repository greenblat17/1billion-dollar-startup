"""Run explicitly under make verify. Each invocation owns one private PostgreSQL."""

import asyncio
import json
import multiprocessing
import os
import secrets
import subprocess
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from multiprocessing.connection import Connection
from pathlib import Path
from threading import Event
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from pydantic import SecretStr
from starlette.types import Message as ASGIMessage
from starlette.types import Receive, Scope, Send
from test_livekit import Provider

from speaky_agent.infrastructure.models import OpenRouter
from speaky_agent.infrastructure.persistence import Postgres
from speaky_agent.main import app
from speaky_agent.runtimes.livekit import LiveKit
from speaky_agent.runtimes.text import (
    Batch,
    Claim,
    Completed,
    HistoryItem,
    Output,
    Profile,
    Start,
    TextRuntime,
    Turn,
)

URL = "/internal/agent/v1/text-turns"
HEADERS = {
    "X-Student-ID": "A",
    "Authorization": "Bearer test-core",
    "X-Correlation-ID": "trace",
}
MESSAGES = [
    {"update_id": "11", "message_id": "21", "text": "I want"},
    {"update_id": "12", "message_id": "22", "text": "to learn"},
]


def batch(key: str, student: str = "A") -> dict[str, Any]:
    return {
        "request_id": key,
        "student_id": student,
        "input": {"type": "batch", "messages": MESSAGES},
    }


@pytest.fixture(scope="module")
def database() -> Iterator[str]:
    password = secrets.token_hex(24)
    container = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "-e",
            "POSTGRES_PASSWORD",
            "-p",
            "127.0.0.1::5432",
            "pgvector/pgvector:0.8.1-pg17",
        ],
        env=os.environ | {"POSTGRES_PASSWORD": password},
        text=True,
    ).strip()
    try:
        address = subprocess.check_output(
            ["docker", "port", container, "5432/tcp"], text=True
        ).strip()
        assert address.startswith("127.0.0.1:")
        for _ in range(90):
            try:
                with psycopg.connect(
                    f"postgresql://postgres:{password}@{address}/postgres"
                ) as db:
                    db.execute(
                        sql.SQL("CREATE ROLE agent LOGIN PASSWORD {}").format(
                            sql.Literal(password)
                        )
                    )
                    db.execute("CREATE SCHEMA agent AUTHORIZATION agent")
                break
            except psycopg.OperationalError:
                time.sleep(0.5)
        else:
            pytest.fail("Private PostgreSQL did not start")
        yield f"postgresql://agent:{password}@{address}/postgres"
    finally:
        subprocess.run(["docker", "stop", "-t", "2", container], check=True)


@pytest.fixture
def db(database: str) -> Iterator[psycopg.Connection]:
    asyncio.run(Postgres(database, 5, 60).migrate())
    with psycopg.connect(database, autocommit=True) as db:
        db.execute("TRUNCATE agent.conversations, agent.text_turns, agent.messages")
        yield db


class Controlled:
    def __init__(self) -> None:
        self.level = "A1"
        self.down = False
        self.fail = False
        self.calls: list[tuple[Profile, list[HistoryItem]]] = []
        self.closed = 0
        self.entered = Event()
        self.release = Event()
        self.release.set()

    async def context(self, student_id: str, correlation_id: str) -> Profile:
        assert correlation_id == "trace"
        if self.down:
            raise ConnectionError
        return Profile(self.level, student_id)

    async def generate(
        self, profile: Profile, history: list[HistoryItem], incoming: Start | Batch
    ) -> list[str]:
        self.calls.append((profile, history))
        try:
            if profile.goal == "A":
                self.entered.set()
                assert await asyncio.to_thread(self.release.wait, 15)
            if self.fail:
                raise RuntimeError("model error")
            return ["first", "second"]
        finally:
            self.closed += 1


def client(database: str, adapter: Controlled) -> TestClient:
    app.state.runtime = TextRuntime(Postgres(database, 5, 60), adapter, adapter, 30)
    app.state.token = b"test-core"
    app.state.io_timeout = 5
    app.state.max_bytes = 4096
    return TestClient(app, base_url="https://agent", headers=HEADERS)


def outputs(db: psycopg.Connection, key: str) -> list[dict[str, str]]:
    return [
        {"message_id": i, "text": text}
        for i, text in db.execute(
            """SELECT message_id,body FROM agent.messages JOIN agent.text_turns ON id=turn_id
           WHERE request_id=%s AND role='assistant' ORDER BY sequence_no""",
            (key,),
        )
    ]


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
    adapter.level = "B1"
    assert api.post(URL, json=batch("A2")).status_code == 200
    assert adapter.calls[-1] == (
        Profile("B1", "A"),
        [
            HistoryItem("user", "I want"),
            HistoryItem("user", "to learn"),
            HistoryItem("assistant", "first"),
            HistoryItem("assistant", "second"),
        ],
    )
    assert adapter.closed == 3


@pytest.mark.parametrize(
    ("fault", "status"), [("core", 503), ("model", 500), ("rollback", 500)]
)
def test_failures(
    database: str, db: psycopg.Connection, fault: str, status: int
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
    runtime = TextRuntime(Postgres(database, 5, 60), adapter, adapter, 30)
    turn = Turn.model_validate(batch("plain"))
    result = asyncio.run(runtime.run(turn, "trace"))
    assert isinstance(result, Completed)
    assert asyncio.run(runtime.run(turn, "trace")) == result
    assert adapter.closed == 1
    assert outputs(db, "plain") == result.model_dump(mode="json")["messages"]


def interrupted_request(database: str, stage: str, pipe: Connection) -> None:
    class Paused(Controlled):
        async def generate(
            self, profile: Profile, history: list[HistoryItem], incoming: Start | Batch
        ) -> list[str]:
            pipe.send("model")
            if stage == "running":
                await asyncio.Event().wait()
            return await super().generate(profile, history, incoming)

    async def lose_response(scope: Scope, receive: Receive, send: Send) -> None:
        async def intercept(message: ASGIMessage) -> None:
            if message["type"] == "http.response.body":
                pipe.send(json.loads(message["body"]))
                await asyncio.Event().wait()

        await app(scope, receive, intercept)

    with TestClient(app):
        client(database, Paused())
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
    store = Postgres(database, 5, 60)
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
            "SELECT id,owner,status FROM agent.text_turns WHERE request_id='lost'"
        ).fetchone()
        assert row and row[2] == ("running" if stage == "expired" else stage)
        claim = Claim(row[0], row[1])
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
                TestClient(app),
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
        with TestClient(app, base_url="https://agent", headers=HEADERS) as restarted:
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
                        messages=(Output(message_id="late", text="late"),),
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


@pytest.fixture
def text_env(database: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    lock = tmp_path / "agent.lock"
    lock.touch()
    for key, value in {
        "AGENT_LOCK_FILE": str(lock),
        "DATABASE_URL": database,
        "CORE_TO_AGENT_TOKEN": "test-core",
        "AGENT_TO_CORE_TOKEN": "test-agent",
        "CORE_URL": "https://core",
        "OPENROUTER_API_KEY": "test-provider",
        "AGENT_MODEL": "synthetic",
        "AGENT_IO_TIMEOUT": "5",
        "AGENT_TURN_TIMEOUT": "15",
        "AGENT_LEASE_SECONDS": "20",
        "AGENT_MODEL_RETRIES": "0",
        "AGENT_MAX_BODY_BYTES": "4096",
    }.items():
        monkeypatch.setenv(key, value)


def test_text_lifespan_and_start(db: psycopg.Connection, text_env: None) -> None:
    with TestClient(app, base_url="https://agent", headers=HEADERS) as api:
        runtime: TextRuntime = app.state.runtime
        adapter = Controlled()
        app.state.runtime = TextRuntime(
            runtime.store, adapter, adapter, runtime.timeout
        )
        start = {
            "request_id": "start",
            "student_id": "A",
            "input": {"type": "start", "update_id": "10", "message_id": "20"},
        }
        response = api.post(URL, json=start)
        assert response.status_code == 200
        assert api.post(URL, json=start).json() == response.json()
        assert adapter.closed == 1
        assert db.execute(
            "SELECT body FROM agent.messages WHERE role='user'"
        ).fetchall() == [("/start",)]
    assert app.state.runtime is None


@pytest.mark.parametrize("ending", ["stop", "length", "error", "eof", "provider_error"])
def test_stream_completion(database: str, db: psycopg.Connection, ending: str) -> None:
    core = Controlled()
    api = client(database, core)
    transport = Provider(ending)
    model = LiveKit(OpenRouter(SecretStr("synthetic"), "synthetic", 5, 1, transport))
    app.state.runtime = TextRuntime(Postgres(database, 5, 60), core, model, 15)
    response = api.post(URL, json=batch("stream"))
    read = api.get(URL + "/stream")
    replay = api.post(URL, json=batch("stream"))
    assert transport.closed and len(transport.requests) == 1
    status = db.execute("SELECT status FROM agent.text_turns").fetchall()
    if ending == "stop":
        assert response.status_code == read.status_code == replay.status_code == 200
        assert response.json() == read.json() == replay.json()
        assert status == [("completed",)]
        assert outputs(db, "stream") == response.json()["messages"]
        assert [item["text"] for item in outputs(db, "stream")] == ["new reply"]
    else:
        assert response.status_code == read.status_code == replay.status_code == 500
        assert status == [("failed",)]
        assert not outputs(db, "stream")
        assert not replay.json()["error"]["retryable"]
        next_api = client(database, core)
        assert next_api.post(URL, json=batch("next")).status_code == 200
        assert core.calls == [(Profile("A1", "A"), [])]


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
