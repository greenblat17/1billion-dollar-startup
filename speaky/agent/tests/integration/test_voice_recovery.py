import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx2
import psycopg
import pytest

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.voice import Control, Prepare, VoiceConflict
from speaky_agent.infrastructure.clients.speaky_core.voice import VoiceCore
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.runtimes.voice_recovery import reconcile


@pytest.mark.parametrize("committed", [False, True])
def test_worker_lost_before_start_ack(
    db: psycopg.Connection, database: str, committed: bool
) -> None:
    async def run() -> None:
        repo = PostgresVoice(Database(database, 5), 30)
        student = StudentID("A")
        reservation = await repo.prepare(
            Prepare("r", student, "trial", "trial", "join", 1), "trace"
        )
        sid = reservation.binding.voice_session_id
        job = await repo.claim(reservation.binding)
        assert job and await repo.ready(job, 1, True)
        await repo.command(student, sid, Control("permit", "trial", 1, "permit_start"))
        db.execute(
            "UPDATE agent.voice_sessions SET lease_expires_at=now() WHERE id=%s", (sid,)
        )
        with pytest.raises(VoiceConflict):
            await repo.lease(job, datetime.now(UTC) + timedelta(seconds=30))
        assert not await repo.activate(job, 1, datetime.now(UTC))
        assert not await repo.ready(job, 1, False)
        actions: list[str] = []
        deliveries: list[bytes] = []

        def core(request: httpx2.Request) -> httpx2.Response:
            body = json.loads(request.content)
            action = request.url.path.split("/")[-1]
            actions.append(action)
            if action == "execution":
                assert body["action"] == "release"
                if len(actions) == 1:
                    return httpx2.Response(503)
                return httpx2.Response(
                    200,
                    json=dict(
                        operation_id=body["operation_id"],
                        student_id=student,
                        status="completed",
                    ),
                )
            if action == "started":
                assert body["operation_id"] == f"{sid}:1:started"
                if not committed:
                    return httpx2.Response(403)
                return httpx2.Response(
                    200,
                    json=dict(
                        operation_id=body["operation_id"],
                        voice_session_id=str(sid),
                        connection_epoch=1,
                        started_at="2027-01-02T15:00:00Z",
                    ),
                )
            assert action == "lesson-results"
            deliveries.append(request.content)
            return httpx2.Response(
                200,
                json=dict(
                    result_id=body["result_id"] if len(deliveries) > 1 else "unrelated"
                ),
            )

        async with httpx2.AsyncClient(
            base_url="https://core", transport=httpx2.MockTransport(core)
        ) as http:
            client = VoiceCore(http)
            await reconcile(repo, client)
            assert (
                not deliveries and (await repo.get(student, sid)).status == "connecting"
            )
            await reconcile(repo, client)
            assert actions == ["execution", "execution", "started", "lesson-results"]
            state = await repo.get(student, sid)
            assert (state.started_at is not None) == committed
            expected = "worker_failure" if committed else "startup_failure"
            assert (
                state.termination_reason == expected
                and json.loads(deliveries[0])["termination_reason"] == expected
            )
            assert await repo.prepare(
                Prepare("r2", student, "another", "trial", "join", 1), "trace"
            )
            await reconcile(repo, client)
            await reconcile(repo, client)
            assert len(deliveries) == 2 and deliveries[0] == deliveries[1]

    asyncio.run(run())
