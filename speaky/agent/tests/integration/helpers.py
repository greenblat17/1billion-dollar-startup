import asyncio
from threading import Event
from typing import Any
from unittest.mock import AsyncMock

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from speaky_agent.api.dependencies import TextDependencies, get_text_dependencies
from speaky_agent.dependencies import build_runtime
from speaky_agent.domain.history import ConversationItem
from speaky_agent.domain.profile import Profile, StudentContext
from speaky_agent.domain.turn import Batch, Start
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.delivery import PostgresDeliveries
from speaky_agent.infrastructure.persistence.turn import PostgresTurnRepository
from speaky_agent.main import create_app
from speaky_agent.runtimes.text import Model, TextRuntime
from speaky_agent.services.onboarding import Onboarding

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
        self.current_trial = AsyncMock(side_effect=AssertionError)
        self.trial_result = AsyncMock(side_effect=AssertionError)
        self.schedule_trial = AsyncMock(side_effect=AssertionError)
        self.lookup = AsyncMock(side_effect=AssertionError)
        self.execution = AsyncMock(side_effect=AssertionError)
        self.save = AsyncMock(side_effect=AssertionError)
        self.level = "A1"
        self.down = False
        self.fail = False
        self.calls: list[tuple[Profile, list[ConversationItem]]] = []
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
        self, context: StudentContext, incoming: Start | Batch, onboarding: Onboarding
    ) -> list[str]:
        profile = context.profile
        self.calls.append((profile, list(context.history)))
        try:
            if profile.goal == "A":
                self.entered.set()
                assert await asyncio.to_thread(self.release.wait, 15)
            if self.fail:
                raise RuntimeError("model error")
            return ["first", "second"]
        finally:
            self.closed += 1


def controlled_app(runtime: TextRuntime, database: str) -> FastAPI:
    app = create_app()
    dependencies = TextDependencies(
        runtime,
        record_delivery=PostgresDeliveries(Database(database, 5)).record,
        token=b"test-core",
        io_timeout=5,
        max_bytes=4096,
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
    return build_runtime(
        PostgresTurnRepository(db, 60),
        core=adapter,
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
        controlled_app(runtime, database), base_url="https://agent", headers=HEADERS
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


ACK = "/internal/agent/v1/delivery-acks"


def accepted(turn: dict[str, Any], index: int = 0) -> dict[str, str | None]:
    message_id = turn["messages"][index]["message_id"]
    final = message_id == turn["final_message_id"]
    return {
        "student_id": turn["student_id"],
        "request_id": turn["request_id"],
        "turn_id": turn["turn_id"],
        "message_id": message_id,
        "workflow_instance_id": turn["workflow_instance_id"] if final else None,
        "final_message_id": message_id if final else None,
        "delivery_id": "d-" + message_id,
        "outcome": "accepted",
        "external_message_id": "tg-" + message_id,
    }
