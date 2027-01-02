"""Each pytest session owns one private PostgreSQL instance."""

import asyncio
import os
import secrets
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from speaky_agent.infrastructure.persistence.database import Database


@pytest.fixture(scope="session")
def database() -> Iterator[str]:
    yield from private_database()


@pytest.fixture
def migration_database() -> Iterator[str]:
    yield from private_database()


def private_database() -> Iterator[str]:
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
    asyncio.run(Database(database, 5).migrate())
    with psycopg.connect(database, autocommit=True) as db:
        db.execute(
            "TRUNCATE agent.conversations, agent.text_turns, agent.messages, agent.voice_sessions, agent.voice_operations, agent.voice_messages"
        )
        yield db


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
