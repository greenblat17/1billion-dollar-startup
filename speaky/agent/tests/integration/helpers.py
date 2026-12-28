import asyncio
from collections.abc import Sequence
from threading import Event
from typing import Any

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from speaky_agent.api.text import TextDependencies, get_text_dependencies
from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.profile import Profile
from speaky_agent.domain.turn import Batch, Start
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.history import PostgresHistoryRepository
from speaky_agent.infrastructure.persistence.turn import PostgresTurnRepository
from speaky_agent.main import create_app
from speaky_agent.runtimes.text import Model, TextRuntime
from speaky_agent.services.context import ContextService
from speaky_agent.services.turn import TurnService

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
        self, profile: Profile, history: Sequence[HistoryItem], incoming: Start | Batch
    ) -> list[str]:
        self.calls.append((profile, list(history)))
        try:
            if profile.goal == "A":
                self.entered.set()
                assert await asyncio.to_thread(self.release.wait, 15)
            if self.fail:
                raise RuntimeError("model error")
            return ["first", "second"]
        finally:
            self.closed += 1


def controlled_app(runtime: TextRuntime) -> FastAPI:
    app = create_app()
    dependencies = TextDependencies(
        runtime, token=b"test-core", io_timeout=5, max_bytes=4096
    )
    app.dependency_overrides[get_text_dependencies] = lambda: dependencies
    return app


def controlled_runtime(
    database: str,
    adapter: Controlled,
    *,
    model: Model | None = None,
    timeout: float = 30,
) -> TextRuntime:
    db = Database(database, 5)
    return TextRuntime(
        turns=TurnService(PostgresTurnRepository(db, 60)),
        context=ContextService(adapter, PostgresHistoryRepository(db)),
        model=model if model is not None else adapter,
        timeout=timeout,
    )


def client(
    database: str,
    adapter: Controlled,
    *,
    model: Model | None = None,
    timeout: float = 30,
) -> TestClient:
    runtime = controlled_runtime(database, adapter, model=model, timeout=timeout)
    return TestClient(
        controlled_app(runtime), base_url="https://agent", headers=HEADERS
    )


def outputs(db: psycopg.Connection, key: str) -> list[dict[str, str]]:
    return [
        {"message_id": i, "text": text}
        for i, text in db.execute(
            """SELECT message_id,body FROM agent.messages JOIN agent.text_turns ON id=turn_id
           WHERE request_id=%s AND role='assistant' ORDER BY sequence_no""",
            (key,),
        )
    ]
