import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import psycopg
from migrations import run_locked, upgrade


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
        async with asyncio.timeout(self.timeout):
            await run_locked(self.dsn, upgrade)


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
