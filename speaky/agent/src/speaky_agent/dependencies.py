import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import httpx2

from speaky_agent.api.dependencies import TextDependencies
from speaky_agent.config import Settings, TextSettings
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.infrastructure.clients.speaky_core.voice import VoiceCore
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.delivery import PostgresDeliveries
from speaky_agent.infrastructure.persistence.history import PostgresHistoryRepository
from speaky_agent.infrastructure.persistence.onboarding import PostgresOnboarding
from speaky_agent.infrastructure.persistence.turn import PostgresTurnRepository
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.runtimes.livekit.session import LiveKit
from speaky_agent.runtimes.text import Model, TextRuntime
from speaky_agent.runtimes.voice_recovery import recover
from speaky_agent.services.context import ContextService
from speaky_agent.services.core import Core
from speaky_agent.services.turn import TurnService


def build_runtime(
    turns: PostgresTurnRepository, *, core: Core, model: Model, timeout: float
) -> TextRuntime:
    return TextRuntime(
        turns=TurnService(turns),
        context=ContextService(core, PostgresHistoryRepository(turns.database)),
        model=model,
        timeout=timeout,
        onboarding=PostgresOnboarding(turns.database, turns.lease),
        deliveries=PostgresDeliveries(turns.database),
    )


@asynccontextmanager
async def text_dependencies(
    settings: Settings, config: TextSettings, *, core: Core | None, model: Model | None
) -> AsyncIterator[TextDependencies]:
    database = Database(
        settings.database_url.get_secret_value(), config.agent_io_timeout
    )
    await database.migrate()
    turns = PostgresTurnRepository(
        database,
        config.agent_lease_seconds,
        now=model.now if isinstance(model, LiveKit) else None,
    )
    await turns.close_interrupted_turns()
    async with AsyncExitStack() as stack:
        if core is None:
            client = await stack.enter_async_context(
                httpx2.AsyncClient(
                    base_url=config.core_url,
                    timeout=config.agent_io_timeout,
                    headers={
                        "Authorization": "Bearer "
                        + config.agent_to_core_token.get_secret_value()
                    },
                )
            )
            core = VoiceCore(client)
        if model is None:
            model = LiveKit(
                OpenRouter(
                    config.openrouter_api_key,
                    config.agent_model,
                    config.agent_io_timeout,
                    config.agent_model_retries,
                )
            )
        runtime = build_runtime(
            turns, core=core, model=model, timeout=config.agent_turn_timeout
        )
        voice = (
            PostgresVoice(database, config.voice_startup_seconds)
            if config.voice_startup_seconds
            else None
        )
        async with asyncio.TaskGroup() as group:
            recovery = (
                group.create_task(recover(voice, core))
                if voice and isinstance(core, VoiceCore)
                else None
            )
            try:
                yield TextDependencies(
                    runtime=runtime,
                    token=config.core_to_agent_token.get_secret_value().encode(),
                    io_timeout=config.agent_io_timeout,
                    max_bytes=config.agent_max_body_bytes,
                    voice=voice,
                )
            finally:
                if recovery:
                    recovery.cancel()
