import fcntl
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from fastapi import FastAPI
from pydantic import ValidationError

from speaky_agent.api.health import router as health_router
from speaky_agent.api.text import TextDependencies
from speaky_agent.api.text import router as text_router
from speaky_agent.config import Settings, TextSettings
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.infrastructure.clients.speaky_core.client import CoreClient
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.history import PostgresHistoryRepository
from speaky_agent.infrastructure.persistence.turn import PostgresTurnRepository
from speaky_agent.runtimes.livekit.session import LiveKit
from speaky_agent.runtimes.text import TextRuntime
from speaky_agent.services.context import ContextService
from speaky_agent.services.turn import TurnService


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
    database = Database(
        settings.database_url.get_secret_value(), config.agent_io_timeout
    )
    await database.migrate()
    turns = PostgresTurnRepository(database, config.agent_lease_seconds)
    await turns.close_interrupted_turns()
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
            turns=TurnService(turns),
            context=ContextService(
                CoreClient(client), PostgresHistoryRepository(database)
            ),
            model=LiveKit(provider),
            timeout=config.agent_turn_timeout,
        )


def create_app() -> FastAPI:
    app = FastAPI(lifespan=lifespan)
    app.include_router(text_router)
    app.include_router(health_router)
    return app


app = create_app()
