import fcntl
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import ValidationError

from speaky_agent.config import Settings, TextSettings
from speaky_agent.dependencies import text_dependencies
from speaky_agent.infrastructure.persistence.database import postgres_ready
from speaky_agent.runtimes.text import Model
from speaky_agent.services.context import Core


@asynccontextmanager
async def lifespan(
    app: FastAPI, *, core: Core | None = None, model: Model | None = None
) -> AsyncIterator[None]:
    try:
        settings = Settings.model_validate({})
    except ValidationError:
        raise RuntimeError(
            "DATABASE_URL must be set to a valid PostgreSQL URL"
        ) from None

    async def check_database() -> bool:
        return await postgres_ready(settings.database_url.get_secret_value())

    app.state.postgres_ready = check_database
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
        async with text_dependencies(settings, config, core=core, model=model) as deps:
            app.state.text = deps
            try:
                yield
            finally:
                app.state.text = None
