import asyncio
from time import monotonic
from typing import Self

import psycopg
import pytest
from fastapi.testclient import TestClient

from speaky_agent.main import create_app

DATABASE_URL = "postgresql://agent:synthetic-secret@localhost/speaky"
READY = {"status": "ready", "checks": {"postgres": "ok"}}
UNAVAILABLE = {"status": "not_ready", "checks": {"postgres": "unavailable"}}


class Postgres:
    def __init__(self) -> None:
        self.available = True
        self.connect_calls = 0
        self.query: str | None = None
        self.closed = False

    async def connect(self, conninfo: str, *, autocommit: bool) -> Self:
        assert conninfo == DATABASE_URL
        self.connect_calls += 1
        if not self.available:
            raise psycopg.OperationalError("PostgreSQL is unavailable")
        return self

    async def close(self) -> None:
        self.closed = True

    async def execute(self, query: str) -> None:
        self.query = query


def test_health_during_postgres_failure_and_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    postgres = Postgres()
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", postgres.connect)

    with TestClient(create_app()) as client:
        response = client.get("/health/live")
        assert (response.status_code, response.json()) == (200, {"status": "ok"})
        assert postgres.connect_calls == 0

        response = client.get("/health/ready")
        assert (response.status_code, response.json()) == (200, READY)
        assert postgres.query == "SELECT 1"
        assert postgres.closed

        postgres.available = False
        response = client.get("/health/live")
        assert (response.status_code, response.json()) == (200, {"status": "ok"})
        assert postgres.connect_calls == 1
        response = client.get("/health/ready")
        assert (response.status_code, response.json()) == (503, UNAVAILABLE)

        postgres.available = True
        response = client.get("/health/ready")
        assert (response.status_code, response.json()) == (200, READY)
        assert postgres.connect_calls == 3


@pytest.mark.parametrize("stall_at", ["connect", "query"])
def test_readiness_times_out_during_postgres_io(
    monkeypatch: pytest.MonkeyPatch, stall_at: str
) -> None:
    postgres = Postgres()

    async def slow_connect(conninfo: str, *, autocommit: bool) -> Postgres:
        await asyncio.sleep(4)
        return await postgres.connect(conninfo, autocommit=autocommit)

    async def slow_execute(query: str) -> None:
        try:
            await asyncio.sleep(4)
        except asyncio.CancelledError:
            if not postgres.closed:
                await asyncio.sleep(4)
            raise

    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", postgres.connect)
    if stall_at == "connect":
        monkeypatch.setattr(psycopg.AsyncConnection, "connect", slow_connect)
    else:
        monkeypatch.setattr(postgres, "execute", slow_execute)

    with TestClient(create_app()) as client:
        started = monotonic()
        response = client.get("/health/ready")
        elapsed = monotonic() - started

    assert (response.status_code, response.json()) == (503, UNAVAILABLE)
    assert 1.9 <= elapsed < 3.5
    if stall_at == "query":
        assert postgres.closed
