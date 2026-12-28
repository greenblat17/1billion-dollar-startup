import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import psycopg


@dataclass(frozen=True)
class Database:
    dsn: str = field(repr=False)
    timeout: float

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[psycopg.AsyncConnection]:
        async with asyncio.timeout(self.timeout):
            async with await psycopg.AsyncConnection.connect(self.dsn) as db:
                yield db

    async def migrate(self) -> None:
        async with self.transaction() as db:
            await db.execute("SELECT pg_advisory_xact_lock(8799301)")
            await db.execute(Path(__file__).with_name("schema.sql").read_bytes())


POSTGRES_TIMEOUT_SECONDS = 2.0


async def postgres_ready(dsn: str) -> bool:
    try:
        async with asyncio.timeout(POSTGRES_TIMEOUT_SECONDS):
            connection = await psycopg.AsyncConnection.connect(dsn, autocommit=True)
            query = asyncio.create_task(connection.execute("SELECT 1"))
            try:
                await asyncio.shield(query)
            finally:
                # Close the probe connection before psycopg can wait for a server-side cancel.
                await connection.close()
                query.cancel()
                await asyncio.gather(query, return_exceptions=True)

    except (psycopg.Error, TimeoutError):
        return False
    return True
