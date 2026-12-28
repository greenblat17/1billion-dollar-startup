import asyncio

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from speaky_agent.config import Settings

router = APIRouter(prefix="/health")
POSTGRES_TIMEOUT_SECONDS = 2.0


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


async def check_postgres(settings: Settings) -> None:
    async with asyncio.timeout(POSTGRES_TIMEOUT_SECONDS):
        connection = await psycopg.AsyncConnection.connect(
            settings.database_url.get_secret_value(), autocommit=True
        )
        query = asyncio.create_task(connection.execute("SELECT 1"))
        try:
            await asyncio.shield(query)
        finally:
            # Close the probe connection before psycopg can wait for a server-side cancel.
            await connection.close()
            query.cancel()
            await asyncio.gather(query, return_exceptions=True)


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    settings: Settings = request.app.state.settings
    try:
        await check_postgres(settings)
    except (psycopg.Error, TimeoutError):
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "checks": {"postgres": "unavailable"}},
        )
    return JSONResponse(content={"status": "ready", "checks": {"postgres": "ok"}})
