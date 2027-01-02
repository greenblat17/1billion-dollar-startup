import asyncio
import logging
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from time import monotonic

from livekit.agents import Agent, AgentSession, JobContext

from speaky_agent.domain.onboarding import Execution, WriteFailed
from speaky_agent.domain.voice import Binding, FluencyEvidence, VoiceConflict, VoiceJob
from speaky_agent.infrastructure.clients.speaky_core.voice import (
    RejectedSignal,
    VoiceCore,
)
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.runtimes.livekit.dto.config import WorkerSettings
from speaky_agent.runtimes.livekit.dto.voice import Dispatch
from speaky_agent.runtimes.livekit.voice import VoiceAdapter
from speaky_agent.runtimes.voice_recovery import release
from speaky_agent.services.context_builder import build_voice_context
from speaky_agent.services.scope import Scope

logger = logging.getLogger(__name__)


def binding(metadata: str, room: str) -> Binding:
    return Dispatch.model_validate_json(metadata).binding(room)


class VoiceExecution:
    def __init__(
        self,
        config: WorkerSettings,
        core: VoiceCore,
        job: VoiceJob,
        scope: Scope,
        repo: PostgresVoice,
    ):
        self.config = config
        self.core = core
        self.job = job
        self.scope = scope
        self.repo = repo
        self.fence = asyncio.Lock()
        self.grant = self._grant(job)

    async def register(self) -> None:
        async with asyncio.timeout(
            (self.job.startup_deadline - datetime.now(UTC)).total_seconds()
        ):
            await self.repo.lease(self.job, self.grant.expires_at)
            await self.core.execution(self.scope, "register", self.grant)

    def _grant(self, job: VoiceJob) -> Execution:
        return Execution(
            job.binding.voice_session_id,
            job.execution_epoch,
            datetime.now(UTC) + timedelta(seconds=self.config.voice_lease_seconds),
        )

    async def renew(self) -> None:
        while True:
            remaining = (self.grant.expires_at - datetime.now(UTC)).total_seconds()
            async with asyncio.timeout(remaining):
                await asyncio.sleep(self.config.voice_renew_seconds)
                async with self.fence:
                    grant = self._grant(self.job)
                    await self.repo.lease(self.job, grant.expires_at)
                    await self.core.execution(self.scope, "renew", grant)
                    self.grant = grant

    async def signal(self, epoch: int, *, ready: bool | None = None) -> datetime | None:
        async with self.fence:
            async with asyncio.timeout(
                (self.grant.expires_at - datetime.now(UTC)).total_seconds()
            ):
                return await self.core.signal(
                    self.scope, self.job, epoch, self.grant, ready=ready
                )


def sasha(instructions: str) -> Agent:
    return Agent(instructions=instructions)


class VoiceWorker:
    def __init__(
        self,
        config: WorkerSettings,
        repo: PostgresVoice,
        core: VoiceCore,
        session_factory: Callable[[], AgentSession[None]],
        agent_factory: Callable[[str], Agent] = sasha,
        evidence: Callable[[str], FluencyEvidence] | None = None,
    ):
        self.config = config
        self.repo = repo
        self.core = core
        self.session_factory = session_factory
        self.agent_factory = agent_factory
        self.evidence = evidence

    async def run(self, ctx: JobContext) -> None:
        if (
            ctx.job.agent_name != self.config.livekit_agent_name
            or not ctx.job.dispatch_id
        ):
            raise VoiceConflict()
        expected = binding(ctx.job.metadata, ctx.job.room.name)
        while (job := await self.repo.claim(expected)) is None:
            await asyncio.sleep(self.config.voice_poll_seconds)
        owner = asyncio.current_task()
        assert owner is not None
        scope = Scope(
            job.student,
            job.trace,
            asyncio.get_running_loop().time() + self.config.voice_hard_cap_seconds
            if job.lesson_type == "trial"
            else float("inf"),
            owner,
        )
        execution = VoiceExecution(self.config, self.core, job, scope, self.repo)
        reason = "startup_failure"
        adapter = None
        cap = asyncio.timeout_at(scope.deadline)
        try:
            async with cap:
                await execution.register()
                adapter = VoiceAdapter(
                    ctx, expected, self.session_factory(), self.evidence
                )
                async with asyncio.TaskGroup() as group:
                    renew = group.create_task(execution.renew())
                    try:
                        reason = await self._call(execution, adapter)
                    finally:
                        renew.cancel()
        except TimeoutError:
            if cap.expired():
                reason = "hard_cap"
            else:
                raise
        finally:
            primary = sys.exception()
            flushed = False
            try:
                try:
                    if adapter:
                        try:
                            await adapter.close()
                        finally:
                            await self._flush(job, adapter)
                        flushed = not adapter.incomplete and reason in (
                            "user_end",
                            "hard_cap",
                        )
                finally:
                    await release(self.repo, self.core, job, reason, flushed=flushed)
            except Exception as exc:
                if primary is None:
                    raise
                logger.error("Voice cleanup failed: %s", type(exc).__name__)

    async def _flush(self, job: VoiceJob, adapter: VoiceAdapter) -> None:
        if adapter.pending:
            batch = tuple(adapter.pending)
            await self.repo.append(job, batch)
            del adapter.pending[: len(batch)]

    async def _call(self, execution: VoiceExecution, adapter: VoiceAdapter) -> str:
        job = execution.job
        startup = asyncio.timeout(
            (job.startup_deadline - datetime.now(UTC)).total_seconds()
        )
        async with startup:
            profile = await self.core.context(job.student, job.trace)
            await adapter.start(build_voice_context(profile), self.agent_factory)
            epoch = job.binding.connection_epoch
            active_since = None
            elapsed = 0
            lost_epoch = None
            while not adapter.closed.is_set():
                await self._flush(job, adapter)
                state = await self.repo.get(job.student, job.binding.voice_session_id)
                if state.termination_reason:
                    return state.termination_reason
                if state.recovery_deadline and state.recovery_deadline <= datetime.now(
                    UTC
                ):
                    return "reconnect_timeout"
                if epoch != state.connection_epoch:
                    adapter.pause()
                    active_since = None
                    if state.started_at is None:
                        pending = await self.repo.unconfirmed_start(job)
                        if pending is not None and pending < state.connection_epoch:
                            try:
                                prior = await execution.signal(pending)
                            except RejectedSignal:
                                prior = None
                            except WriteFailed:
                                await asyncio.sleep(self.config.voice_poll_seconds)
                                continue
                            if prior is not None:
                                await self.repo.acknowledge(job, prior)
                                startup.reschedule(None)
                    epoch = state.connection_epoch
                    adapter.lost.clear()
                if state.agent_ready and (
                    not adapter.connected or adapter.lost.is_set()
                ):
                    adapter.pause()
                    active_since = None
                    lost_epoch = epoch
                    if await self.repo.ready(job, epoch, False):
                        await self._report_ready(execution, epoch, False)
                elif (
                    adapter.connected and not state.agent_ready and lost_epoch != epoch
                ):
                    adapter.lost.clear()
                    if await self.repo.ready(job, epoch, True):
                        await self._report_ready(execution, epoch, True)
                elif state.permitted and active_since is None:
                    started = state.started_at
                    if started is None:
                        try:
                            started = await execution.signal(epoch)
                        except WriteFailed:
                            await asyncio.sleep(self.config.voice_poll_seconds)
                            continue
                        assert started is not None
                        await self.repo.acknowledge(job, started)
                        startup.reschedule(None)
                    if (
                        not adapter.lost.is_set()
                        and await self.repo.activate(job, epoch, started)
                        and adapter.connected
                        and not adapter.lost.is_set()
                        and not adapter.closed.is_set()
                    ):
                        active_since = monotonic()
                        elapsed = state.elapsed_ms
                        adapter.enable(greet=state.started_at is None)
                elif active_since is not None:
                    total = elapsed + int((monotonic() - active_since) * 1000)
                    if not await self.repo.checkpoint(job, epoch, total):
                        adapter.pause()
                        active_since = None
                await asyncio.sleep(self.config.voice_poll_seconds)
            return "worker_failure"

    async def _report_ready(
        self, execution: VoiceExecution, epoch: int, ready: bool
    ) -> None:
        job = execution.job
        while True:
            try:
                await execution.signal(epoch, ready=ready)
                return
            except WriteFailed:
                await asyncio.sleep(self.config.voice_poll_seconds)
                state = await self.repo.get(job.student, job.binding.voice_session_id)
                if state.connection_epoch != epoch or state.termination_reason:
                    return
                if state.recovery_deadline and state.recovery_deadline <= datetime.now(
                    UTC
                ):
                    return
