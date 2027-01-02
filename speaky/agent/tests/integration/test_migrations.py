import asyncio
import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from speaky_agent.infrastructure.persistence.database import Database


def cli(dsn: str, *args: str) -> str:
    return subprocess.check_output(
        [sys.executable, "-m", "alembic", *args],
        cwd=Path(__file__).resolve().parents[2],
        env=os.environ | {"DATABASE_URL": dsn},
        text=True,
    )


def test_concurrent_first_start(migration_database: str) -> None:
    database = Database(migration_database, 10)

    async def start() -> None:
        await asyncio.gather(database.migrate(), database.migrate())

    asyncio.run(start())
    assert "0012 (head)" in cli(migration_database, "current")
    with psycopg.connect(migration_database) as db:
        assert db.execute(
            "SELECT version_num FROM agent.alembic_version"
        ).fetchall() == [("0012",)]
        assert db.execute(
            "SELECT to_regclass('public.alembic_version')"
        ).fetchone() == (None,)


@pytest.mark.parametrize("revision", ["0001", "0002"])
def test_adopt_unversioned_database(migration_database: str, revision: str) -> None:
    cli(migration_database, "upgrade", revision)
    with psycopg.connect(migration_database) as db:
        db.execute("DROP TABLE agent.alembic_version")
        db.execute("INSERT INTO agent.conversations(student_id) VALUES ('student')")
        db.execute("""
            INSERT INTO agent.text_turns(id, request_id, student_id, input, status, expires_at)
            VALUES (gen_random_uuid(), 'request', 'student', '{}', 'completed', now())
        """)
        db.execute("""
            INSERT INTO agent.messages(turn_id, role, message_id, body)
            SELECT id, 'assistant', 'reply', 'hello' FROM agent.text_turns
        """)
        if revision == "0002":
            db.execute(
                "UPDATE agent.text_turns SET goal_outcome = 'confirmed', goal_text = 'work'"
            )
            db.execute("UPDATE agent.conversations SET execution_epoch = 7")

    asyncio.run(Database(migration_database, 10).migrate())
    cli(migration_database, "upgrade", "head")
    with psycopg.connect(migration_database) as db:
        assert db.execute(
            "SELECT version_num FROM agent.alembic_version"
        ).fetchall() == [("0012",)]
        rows = db.execute("""
            SELECT body, execution_epoch, goal_outcome, goal_text, received_at
            FROM agent.messages m JOIN agent.text_turns t ON m.turn_id = t.id
            JOIN agent.conversations USING (student_id)
        """).fetchall()
        assert rows == (
            [("hello", 7, "confirmed", "work", None)]
            if revision == "0002"
            else [("hello", 0, None, None, None)]
        )
