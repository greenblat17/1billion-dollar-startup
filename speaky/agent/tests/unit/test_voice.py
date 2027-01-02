import asyncio
import json
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import httpx2
import pytest
from livekit.agents import JobContext

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.onboarding import Execution, WriteFailed
from speaky_agent.domain.voice import Binding, VoiceConflict, VoiceJob
from speaky_agent.infrastructure.clients.speaky_core.voice import VoiceCore
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.runtimes.livekit.dto.config import Providers, WorkerSettings
from speaky_agent.runtimes.livekit.voice import pipeline
from speaky_agent.runtimes.voice import VoiceWorker, binding
from speaky_agent.services.scope import Scope


@pytest.mark.parametrize(
    "changed",
    [
        {"room_name": "other"},
        {"voice_session_id": str(uuid4())},
        {"participant_identity": "foreign"},
        {"connection_epoch": True},
        {"connection_epoch": 0},
        {"student_id": "injected"},
    ],
)
def test_invalid_dispatch(changed: dict[str, object]) -> None:
    expected = Binding(uuid4(), 1)
    metadata = dict(
        voice_session_id=str(expected.voice_session_id),
        connection_epoch=1,
        participant_identity=expected.participant_identity,
        room_name=expected.room_name,
    )
    assert binding(json.dumps(metadata), expected.room_name) == expected
    with pytest.raises((VoiceConflict, ValueError)):
        binding(json.dumps(metadata | changed), expected.room_name)
    with pytest.raises(VoiceConflict):
        binding(json.dumps(metadata), "wrong-room")


@pytest.mark.parametrize(
    "changed",
    [
        {"operation_id": "wrong"},
        {"voice_session_id": "other"},
        {"connection_epoch": 2},
        {"connection_epoch": True},
        {"started_at": "2027-01-02T15:00:00+02:00"},
        {"started_at": "invalidZ"},
        {},
    ],
)
def test_unknown_start_reuses_key_and_requires_correlated_ack(
    changed: dict[str, object],
) -> None:
    async def run() -> None:
        deadline = datetime.now(UTC) + timedelta(seconds=30)
        current = asyncio.current_task()
        assert current
        scope = Scope(
            StudentID("student"),
            "trace",
            asyncio.get_running_loop().time() + 5,
            current,
        )
        job = VoiceJob(
            Binding(uuid4(), 1), scope.student, "lesson", uuid4(), "trace", 8, deadline
        )
        grant = Execution(job.binding.voice_session_id, 8, deadline)
        sent: list[bytes] = []

        def core(request: httpx2.Request) -> httpx2.Response:
            sent.append(request.content)
            if len(sent) == 1:
                raise httpx2.ReadTimeout("Lost ACK")
            body = json.loads(request.content)
            assert (
                body["execution"]["execution_epoch"] == 8
                and body["connection_epoch"] == 1
            )
            ack = dict(
                operation_id=body["operation_id"],
                voice_session_id=str(job.binding.voice_session_id),
                connection_epoch=1,
                started_at="2027-01-02T15:00:00Z",
            )
            return httpx2.Response(200, json=ack | changed)

        async with httpx2.AsyncClient(
            base_url="https://core", transport=httpx2.MockTransport(core)
        ) as http:
            signal = VoiceCore(http).signal(scope, job, 1, grant)
            if changed:
                with pytest.raises(WriteFailed):
                    await signal
            else:
                assert await signal == datetime(2027, 1, 2, 15, tzinfo=UTC)
        assert len(sent) == 2 and sent[0] == sent[1]

    asyncio.run(run())


def test_provider_construction_without_network() -> None:
    async def run() -> None:
        settings = Providers.model_validate(
            {key: "synthetic" for key in Providers.model_fields}
        )
        async with AsyncExitStack() as stack:
            session = pipeline(settings, stack)
            await session.aclose()

    asyncio.run(run())


def test_cancellation_during_registration_never_opens_audio_or_releases_admission_without_ack() -> (
    None
):
    async def run() -> None:
        settings = WorkerSettings.model_validate(
            dict(
                livekit_agent_name="test",
                core_url="https://core",
                agent_to_core_token="test",
                agent_io_timeout=1,
                voice_startup_seconds=30,
                voice_lease_seconds=15,
                voice_renew_seconds=3,
                voice_poll_seconds=0.15,
                voice_hard_cap_seconds=90,
            )
        )
        expected = Binding(uuid4(), 1)
        ctx = Mock(spec=JobContext)
        ctx.job.agent_name = "test"
        ctx.job.dispatch_id = "dispatch"
        ctx.job.room.name = expected.room_name
        ctx.job.metadata = json.dumps(
            dict(
                room_name=expected.room_name,
                participant_identity=expected.participant_identity,
                connection_epoch=1,
                voice_session_id=str(expected.voice_session_id),
            )
        )
        repo = Mock(spec=PostgresVoice)
        repo.claim.return_value = VoiceJob(
            expected,
            StudentID("A"),
            "lesson",
            uuid4(),
            "trace",
            1,
            datetime.now(UTC) + timedelta(seconds=30),
        )
        factory = Mock()
        entered = asyncio.Event()
        actions: list[str] = []

        async def handler(request: httpx2.Request) -> httpx2.Response:
            actions.append(json.loads(request.content)["action"])
            if actions[-1] == "register":
                entered.set()
                await asyncio.Event().wait()
            return httpx2.Response(503)

        async with httpx2.AsyncClient(
            base_url=settings.core_url, transport=httpx2.MockTransport(handler)
        ) as client:
            task = asyncio.create_task(
                VoiceWorker(settings, repo, VoiceCore(client), factory).run(ctx)
            )
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert actions == ["register", "release"]
        factory.assert_not_called()
        repo.finish.assert_not_awaited()

    asyncio.run(run())
