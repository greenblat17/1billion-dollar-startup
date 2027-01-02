import logging
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from functools import partial

import httpx2
from livekit.agents import AgentServer, JobContext, JobRequest, cli

from speaky_agent.config import Settings
from speaky_agent.domain.voice import VoiceConflict
from speaky_agent.infrastructure.clients.speaky_core.voice import VoiceCore
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.runtimes.livekit.dto.config import Providers, WorkerSettings
from speaky_agent.runtimes.livekit.voice import pipeline
from speaky_agent.runtimes.voice import VoiceWorker, binding

logger = logging.getLogger(__name__)


async def request_job(
    request: JobRequest, *, repo: PostgresVoice, agent_name: str
) -> None:
    try:
        if (
            not request.job.dispatch_id
            or request.agent_name != agent_name
            or not await repo.pending(binding(request.job.metadata, request.room.name))
        ):
            raise VoiceConflict()
    except (ValueError, VoiceConflict):
        await request.reject()
        return
    await request.accept()


def register(
    server: AgentServer,
    entry: Callable[[JobContext], Awaitable[None]],
    repo: PostgresVoice,
    agent_name: str,
) -> None:
    server.rtc_session(
        entry,
        agent_name=agent_name,
        on_request=partial(request_job, repo=repo, agent_name=agent_name),
    )


async def entrypoint(ctx: JobContext) -> None:
    try:
        config = WorkerSettings.model_validate({})
        providers = Providers.model_validate({})
        database = Database(
            Settings.model_validate({}).database_url.get_secret_value(),
            config.agent_io_timeout,
        )
        async with (
            AsyncExitStack() as stack,
            httpx2.AsyncClient(
                base_url=config.core_url,
                timeout=config.agent_io_timeout,
                headers={
                    "Authorization": "Bearer "
                    + config.agent_to_core_token.get_secret_value()
                },
            ) as client,
        ):
            worker = VoiceWorker(
                config,
                PostgresVoice(database, config.voice_startup_seconds),
                VoiceCore(client),
                lambda: pipeline(providers, stack),
            )
            await worker.run(ctx)
    except Exception as exc:
        logger.error("Voice job stopped: %s", type(exc).__name__)
    finally:
        ctx.shutdown()


if __name__ == "__main__":
    settings = WorkerSettings.model_validate({})
    Providers.model_validate({})
    server = AgentServer()
    database = Database(
        Settings.model_validate({}).database_url.get_secret_value(),
        settings.agent_io_timeout,
    )
    register(
        server,
        entrypoint,
        PostgresVoice(database, settings.voice_startup_seconds),
        settings.livekit_agent_name,
    )
    cli.run_app(server)
