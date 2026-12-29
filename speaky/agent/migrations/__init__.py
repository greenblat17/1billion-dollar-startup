"""Run Alembic on the Agent database from startup or the CLI."""

from collections.abc import Callable
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool


async def run_locked(dsn: str, action: Callable[[Connection], None]) -> None:
    engine = create_async_engine(
        "postgresql+psycopg://",
        async_creator=lambda: psycopg.AsyncConnection.connect(dsn),
        poolclass=NullPool,
    )
    async with engine.begin() as connection:
        # Serialize version discovery as well as DDL, including first startup.
        await connection.exec_driver_sql("SELECT pg_advisory_xact_lock(8799301)")
        await connection.run_sync(action)


def upgrade(connection: Connection) -> None:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent))
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
