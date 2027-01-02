import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.voice import (
    Control,
    Prepare,
    ReliableTimings,
    Stop,
    UnknownEvidence,
    VoiceConflict,
    VoiceMessage,
)
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.main import create_app

from .helpers import HEADERS, Controlled


@pytest.mark.parametrize("crash", [False, True])
def test_voice_history(
    db: psycopg.Connection,
    database: str,
    text_env: None,
    monkeypatch: pytest.MonkeyPatch,
    crash: bool,
) -> None:
    monkeypatch.setenv("VOICE_STARTUP_SECONDS", "30")
    student = StudentID("A")
    repo = PostgresVoice(Database(database, 5), 30)
    original = datetime(2026, 1, 1, 0, 1, 2, 123456, tzinfo=UTC)
    first = VoiceMessage("hello", "assistant", "Hello", original, False, "delivered")
    second = VoiceMessage(
        "answer",
        "user",
        "Yes",
        None,
        stt="final",
        fluency_evidence=ReliableTimings("audio_alignment", 1320, (210, 115)),
    )
    last = VoiceMessage(
        "last",
        "user",
        "No",
        original + timedelta(seconds=30),
        stt="final",
        fluency_evidence=UnknownEvidence("vad", "unreliable"),
    )

    async def exercise():
        reservation = await repo.prepare(
            Prepare("r", student, "trial", "trial", "join", 1), "trace"
        )
        job = await repo.claim(reservation.binding)
        sid = reservation.binding.voice_session_id
        assert job and await repo.ready(job, 1, True)
        await repo.command(student, sid, Control("p", "trial", 1, "permit_start"))
        assert await repo.activate(job, 1, datetime.now(UTC))
        assert await repo.checkpoint(job, 1, 24678)
        await repo.append(job, (first, second))
        await repo.append(job, (first, second))
        with pytest.raises(VoiceConflict, match="IDEMPOTENCY_CONFLICT"):
            await repo.append(job, (replace(second, text="changed"),))
        with pytest.raises(VoiceConflict):
            await repo.append(replace(job, execution_epoch=0), (last,))
        with pytest.raises(VoiceConflict):
            await repo.result(student, sid)
        assert db.execute("SELECT count(*) FROM agent.voice_messages").fetchone() == (
            2,
        )
        if crash:
            db.execute("UPDATE agent.voice_sessions SET lease_expires_at=now()")
            with pytest.raises(VoiceConflict):
                await repo.append(job, (last,))
            (lost,) = await repo.expired()
            await repo.finish(lost, "startup_failure")
        else:
            await repo.append(
                job, tuple(replace(first, message_id=str(i)) for i in range(48))
            )
            await repo.command(student, sid, Stop("stop", "trial", "user_end"))
            await repo.append(job, (last,))
            await repo.finish(job, "user_end", flushed=True)
        result = await repo.result(student, sid)
        assert result.duration_seconds == 24 and result.transcript_complete != crash
        assert result.termination_reason == ("worker_failure" if crash else "user_end")
        assert await repo.pending_results() == [result]
        await repo.delivered(sid)
        await repo.finish(job, "worker_failure")
        assert await repo.result(student, sid) == result
        assert not await repo.pending_results()
        with pytest.raises(VoiceConflict):
            await repo.result(StudentID("B"), sid)
        with pytest.raises(VoiceConflict):
            await repo.append(job, (replace(last, message_id="late"),))
        return result

    result = asyncio.run(exercise())
    double = Controlled()
    with TestClient(
        create_app(core=double, model=double), base_url="https://agent", headers=HEADERS
    ) as client:
        path = f"/internal/agent/v1/conversations/{result.conversation_id}/history"
        params = dict(
            after_sequence_no=0, to_sequence_no=result.transcript_to_sequence_no
        )
        assert (
            client.get(
                path, params=params, headers={"Authorization": "Bearer wrong"}
            ).status_code
            == 401
        )
        assert (
            client.get(path, params=params, headers={"X-Student-ID": "B"}).status_code
            == 404
        )
        assert (
            client.get(
                path,
                params=params
                | {"to_sequence_no": result.transcript_to_sequence_no + 1},
            ).status_code
            == 404
        )
        assert (
            client.get(path, params=params | {"after_sequence_no": -1}).status_code
            == 422
        )
        page = client.get(path, params=params).json()
        assert page["transcript_complete"] != crash and page["has_more"] != crash
        rows = page["messages"]
        assert rows[0]["occurred_at"] == "2026-01-01T00:01:02.123456Z"
        assert rows[1]["occurred_at"] is None and rows[1]["interrupted"] is None
        assert rows[1]["fluency_evidence"] == dict(
            kind="reliable_timings",
            source="audio_alignment",
            speech_ms=1320,
            pauses_ms=[210, 115],
        )
        tail = client.get(
            path, params=params | {"after_sequence_no": rows[-1]["sequence_no"]}
        ).json()
        assert (
            not tail["has_more"]
            and tail["transcript_complete"] == page["transcript_complete"]
        )
        if crash:
            assert not tail["messages"] and len(rows) == 2
        else:
            assert len(rows) == 50
            (row,) = tail["messages"]
            assert (
                row["message_id"] == "last"
                and row["sequence_no"] == result.transcript_to_sequence_no
            )
            assert row["fluency_evidence"] == dict(
                kind="unknown", source="vad", reason="unreliable"
            )
