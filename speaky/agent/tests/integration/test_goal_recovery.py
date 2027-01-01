import asyncio
import json
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx2
import psycopg
import pytest
from pydantic import SecretStr

from speaky_agent.dependencies import build_runtime
from speaky_agent.domain.ids import MessageID, RequestID, StudentID, UpdateID
from speaky_agent.domain.turn import Batch, Message, Turn, TurnError
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.infrastructure.clients.speaky_core.client import CoreClient
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.onboarding import PostgresOnboarding
from speaky_agent.infrastructure.persistence.turn import PostgresTurnRepository
from speaky_agent.runtimes.livekit.session import LiveKit

from .onboarding import (
    EXPERIENCE,
    GOAL,
    GREETING,
    LEVEL,
    Dialogue,
    StudentAPI,
    application,
    send,
)
from .test_migrations import cli


@pytest.mark.usefixtures("text_env")
@pytest.mark.parametrize("delay", ["register", "lookup", "renew", "cancel", "pending"])
def test_stop_blocks_late_effects(
    database: str, db: psycopg.Connection, delay: str
) -> None:
    core = StudentAPI("before" if delay in ("lookup", "renew", "pending") else "")

    async def run() -> None:
        entered = asyncio.Event()

        async def respond(request: httpx2.Request) -> httpx2.Response:
            response = core(request)
            action = None
            if "/operations/" in request.url.path:
                action = "lookup"
                if delay == "pending" and core.calls.count("lookup") <= 16:
                    entered.set()
                    return httpx2.Response(
                        202,
                        json={
                            "operation_id": core.writes[0]["operation_id"],
                            "student_id": "A",
                            "status": "running",
                        },
                    )
            elif request.content:
                action = json.loads(request.content).get("action")
            if action == ("register" if delay == "cancel" else delay):
                entered.set()
                await asyncio.sleep(2.5)
            return response

        async with httpx2.AsyncClient(
            base_url="https://core", transport=httpx2.MockTransport(respond)
        ) as http:
            runtime = build_runtime(
                PostgresTurnRepository(Database(database, 5), 20),
                core=CoreClient(http),
                model=LiveKit(
                    OpenRouter(SecretStr("synthetic"), "synthetic", 5, 0, Dialogue())
                ),
                timeout=15 if delay == "cancel" else 1.5,
            )
            turn = Turn(
                RequestID("one"),
                StudentID("A"),
                Batch((Message(UpdateID("1"), MessageID("1"), GOAL),)),
            )
            job = asyncio.create_task(runtime.run(turn, "trace"))
            await asyncio.wait_for(entered.wait(), 5)
            if delay == "cancel":
                job.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await job
            else:
                assert await job == TurnError.TIMEOUT

    asyncio.run(run())
    assert core.calls[-1] == "release"
    assert len(core.writes) == int(delay in ("lookup", "renew", "pending"))
    assert not core.result
    assert db.execute(
        "SELECT status, onboarding_version FROM agent.text_turns JOIN agent.conversations USING(student_id)"
    ).fetchall() == [("failed", 0)]
    with application(core, Dialogue()) as restarted:
        assert send(restarted, "next", "/start") == GREETING
    assert not core.result


@pytest.mark.usefixtures("text_env")
@pytest.mark.parametrize("interruption", ["none", "commit", "lookup"])
def test_restore_goal_call(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, interruption: str
) -> None:
    class LostLookup(StudentAPI):
        unavailable = interruption == "lookup"

        def __call__(self, request: httpx2.Request) -> httpx2.Response:
            if self.unavailable and "/operations/" in request.url.path:
                return httpx2.Response(503)
            return super().__call__(request)

    async def crash(*args: object) -> None:
        raise RuntimeError("interrupted after Core commit")

    core, dialogue = LostLookup("after" if interruption == "lookup" else ""), Dialogue()
    with application(core, dialogue) as api:
        assert send(api, "1", "/start") == GREETING
        with monkeypatch.context() as patch:
            if interruption == "commit":
                patch.setattr(PostgresOnboarding, "confirm", crash)
            send(api, "2", GOAL, status=500 if interruption == "commit" else 200)
    if core.unavailable:
        with application(core, dialogue) as retry:
            send(retry, "still-unknown", "/start", status=503)
        assert len(dialogue.requests) == 3
        assert db.execute("SELECT goal_event FROM agent.conversations").fetchall() == [
            (None,)
        ]
    core.unavailable = False
    with application(core, dialogue) as restarted:
        expected = EXPERIENCE if interruption == "none" else LEVEL
        dialogue.replies["/start"] = expected
        assert send(restarted, "3", "/start") == expected
    assert len(core.writes) == 1
    assert core.calls.count("lookup") == int(interruption != "none")
    key = core.result["operation_id"]
    assert db.execute(
        "SELECT goal_event::text FROM agent.conversations"
    ).fetchall() == [(key,)]
    assert db.execute("""SELECT id::text, goal_call_id, goal_category, goal_outcome
        FROM agent.text_turns WHERE request_id='2'""").fetchall() == [
        (key, "call-2", "work", "confirmed")
    ]
    messages: list[dict[str, Any]] = dialogue.requests[-1]["messages"]
    (call,) = [m for m in messages if m.get("tool_calls")]
    (result,) = [m for m in messages if m["role"] == "tool"]
    assert messages[3:6] == [dict(role="user", content=GOAL), call, result]
    (function,) = call["tool_calls"]
    assert function["id"] == result["tool_call_id"] == "call-2"
    assert function["function"] == dict(
        name="save_goal", arguments=json.dumps(dict(category="work"))
    )
    assert json.loads(result["content"]) == dict(
        success=True,
        code="SAVED",
        data=dict(goal="work", profile_fields=[], trial="intro"),
    )
    if interruption == "none":
        assert [call, result] == dialogue.requests[2]["messages"][-2:]
    assert (
        GOAL in messages[0]["content"]
        and '"goal_category": "work"' in messages[0]["content"]
    )
    assert [m["content"] for m in messages if m["role"] == "user"] == [
        "/start",
        GOAL,
        "/start",
    ]
    assert messages[-1]["content"] == "/start"
    if interruption == "none":
        assert messages[-2]["content"] == LEVEL
    assert not dialogue.requests[-1].get("tools")


@pytest.mark.usefixtures("text_env")
@pytest.mark.parametrize("legacy", [False, True])
def test_existing_core_goal_has_no_local_event(
    db: psycopg.Connection, legacy: bool
) -> None:
    if legacy:
        start = uuid4()
        db.execute(
            "INSERT INTO agent.conversations(student_id,onboarding_version,goal_event) VALUES('A',1,%s)",
            (start,),
        )
        db.execute(
            """INSERT INTO agent.text_turns(id,request_id,student_id,input,status,expires_at)
            VALUES(%s,'old','A','{"type":"start"}','completed',now())""",
            (start,),
        )
    core, dialogue = StudentAPI(), Dialogue()
    core.result = {
        "goal": {"goal_id": "existing", "category_id": "work", "original_text": GOAL}
    }
    with application(core, dialogue) as api:
        assert send(api, "1", "/start") == LEVEL
    assert db.execute(
        "SELECT onboarding_version,goal_event FROM agent.conversations"
    ).fetchall() == [(1, None)]
    assert not core.calls and not dialogue.requests[-1].get("tools")


@pytest.fixture
def legacy_goal_db(
    text_env: None, migration_database: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[psycopg.Connection]:
    monkeypatch.setenv("DATABASE_URL", migration_database)
    cli(migration_database, "upgrade", "0002")
    with psycopg.connect(migration_database, autocommit=True) as db:
        # This layout predates both Alembic and persisted goal tool outcomes.
        db.execute("DROP TABLE agent.alembic_version")
        db.execute(
            "ALTER TABLE agent.text_turns DROP COLUMN goal_call_id, DROP COLUMN goal_outcome"
        )
        yield db


def test_upgrade_recovers_legacy_command_without_inventing_call_id(
    legacy_goal_db: psycopg.Connection,
) -> None:
    db = legacy_goal_db
    original = uuid4()
    core, dialogue = StudentAPI(), Dialogue()
    core.writes.append({"operation_id": str(original)})
    core.result = {
        "status": "completed",
        "operation_id": str(original),
        "student_id": "A",
        "goal": {"goal_id": "g1", "category_id": "work", "original_text": GOAL},
    }
    db.execute("INSERT INTO agent.conversations(student_id) VALUES('A')")
    db.execute(
        """INSERT INTO agent.text_turns(id,request_id,student_id,input,status,expires_at,goal_category,goal_text)
        VALUES(%s,'old','A','{}','failed',now(),'work',%s)""",
        (original, GOAL),
    )
    with application(core, dialogue) as api:
        assert send(api, "1", "/start") == LEVEL
    assert core.calls == ["lookup"]
    assert db.execute("SELECT goal_event FROM agent.conversations").fetchall() == [
        (original,)
    ]
    assert all(m["role"] != "tool" for m in dialogue.requests[-1]["messages"])
    assert db.execute(
        "SELECT goal_call_id,goal_outcome FROM agent.text_turns WHERE id=%s",
        (original,),
    ).fetchall() == [(None, "confirmed")]
