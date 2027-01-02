import asyncio
import logging
from datetime import UTC, datetime

from speaky_agent.domain.onboarding import Execution
from speaky_agent.domain.voice import VoiceJob
from speaky_agent.infrastructure.clients.speaky_core.voice import (
    RejectedSignal,
    VoiceCore,
)
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.services.scope import Scope

logger = logging.getLogger(__name__)


async def release(
    repo: PostgresVoice,
    core: VoiceCore,
    job: VoiceJob,
    reason: str,
    *,
    flushed: bool = False,
) -> None:
    owner = asyncio.current_task()
    assert owner
    scope = Scope(job.student, job.trace, float("inf"), owner)
    grant = Execution(
        job.binding.voice_session_id,
        job.execution_epoch,
        datetime.fromtimestamp(0, UTC),
    )
    await core.execution(scope, "release", grant)
    if (epoch := await repo.unconfirmed_start(job)) is not None:
        try:
            started = await core.signal(scope, job, epoch, grant)
        except RejectedSignal:
            started = None
        if started is not None:
            await repo.acknowledge(job, started)
    await repo.finish(job, reason, flushed=flushed)


async def reconcile(repo: PostgresVoice, core: VoiceCore) -> None:
    for job in await repo.expired():
        try:
            await release(repo, core, job, "startup_failure")
        except Exception as exc:
            logger.warning("Voice release pending: %s", type(exc).__name__)
    for result in await repo.pending_results():
        try:
            await core.deliver(result)
            await repo.delivered(result.session_id)
        except Exception as exc:
            logger.warning("Voice result pending: %s", type(exc).__name__)


async def recover(repo: PostgresVoice, core: VoiceCore) -> None:
    while True:
        try:
            await reconcile(repo, core)
        except Exception as exc:
            logger.warning("Voice recovery unavailable: %s", type(exc).__name__)
        await asyncio.sleep(1)
