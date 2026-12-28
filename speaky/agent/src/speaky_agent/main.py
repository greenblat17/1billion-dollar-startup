import asyncio
import fcntl
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from speaky_agent.api.text import TextDependencies, router
from speaky_agent.config import Settings, TextSettings
from speaky_agent.infrastructure.models.openrouter import OpenRouter
from speaky_agent.infrastructure.persistence.postgres import Postgres
from speaky_agent.infrastructure.speaky_core.client import CoreClient
from speaky_agent.runtimes.livekit.session import LiveKit
from speaky_agent.runtimes.text import TextRuntime

POSTGRES_TIMEOUT_SECONDS = 2.0


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    try:
        settings = Settings.model_validate({})
    except ValidationError:
        raise RuntimeError(
            "DATABASE_URL must be set to a valid PostgreSQL URL"
        ) from None
    app.state.settings = settings
    app.state.text = None
    if not any(key.upper() in os.environ for key in TextSettings.model_fields):
        yield
        return

    try:
        config = TextSettings.model_validate({})
    except ValidationError:
        raise RuntimeError("Invalid Agent text configuration") from None
    with config.agent_lock_file.open("r+b") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another text Agent is running") from None
        async with text_runtime(settings, config) as runtime:
            app.state.text = TextDependencies(
                runtime=runtime,
                token=config.core_to_agent_token.get_secret_value().encode(),
                io_timeout=config.agent_io_timeout,
                max_bytes=config.agent_max_body_bytes,
            )
            try:
                yield
            finally:
                app.state.text = None


@asynccontextmanager
async def text_runtime(
    settings: Settings, config: TextSettings
) -> AsyncIterator[TextRuntime]:
    store = Postgres(
        settings.database_url.get_secret_value(),
        config.agent_io_timeout,
        config.agent_lease_seconds,
    )
    await store.migrate()
    await store.close_interrupted_turns()
    provider = OpenRouter(
        config.openrouter_api_key,
        config.agent_model,
        config.agent_io_timeout,
        config.agent_model_retries,
    )
    async with httpx2.AsyncClient(
        base_url=config.core_url,
        timeout=config.agent_io_timeout,
        headers={
            "Authorization": "Bearer " + config.agent_to_core_token.get_secret_value()
        },
    ) as client:
        yield TextRuntime(
            store, CoreClient(client), LiveKit(provider), config.agent_turn_timeout
        )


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


def create_app() -> FastAPI:
    app = FastAPI(lifespan=lifespan)
    app.include_router(router)
    app.get("/health/live")(live)
    app.get("/health/ready")(ready)
    return app


app = create_app()
