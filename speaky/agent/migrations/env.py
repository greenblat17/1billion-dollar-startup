import asyncio
import os

from alembic import context
from sqlalchemy import Connection

from migrations import run_locked


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, version_table_schema="agent")
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("Agent migrations require a live PostgreSQL connection")

connection = context.config.attributes.get("connection")
if connection is None:
    asyncio.run(run_locked(os.environ["DATABASE_URL"], migrate))
else:
    migrate(connection)
