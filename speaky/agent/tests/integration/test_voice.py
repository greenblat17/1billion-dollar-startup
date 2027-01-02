import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from speaky_agent.domain.voice import Binding, VoiceConflict
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.main import create_app

from .helpers import HEADERS, URL, Controlled, batch

VOICE = "/internal/agent/v1/voice-sessions"
PREPARE = {
    "request_id": "r",
    "student_id": "A",
    "lesson_id": "lesson",
    "type": "trial",
    "intent": "join",
    "connection_epoch": 1,
}


def test_voice_reservation(
    db: psycopg.Connection,
    database: str,
    text_env: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOICE_STARTUP_SECONDS", "30")
    double = Controlled()
    with TestClient(
        create_app(core=double, model=double), base_url="https://agent", headers=HEADERS
    ) as client:
        assert (
            client.post(
                VOICE, json=PREPARE, headers={"Authorization": "Bearer test-agent"}
            ).status_code
            == 401
        )
        assert (
            client.post(VOICE, json=PREPARE, headers={"X-Student-ID": "B"}).status_code
            == 403
        )
        assert (
            client.post(VOICE, json=PREPARE | {"connection_epoch": True}).status_code
            == 422
        )
        with ThreadPoolExecutor(2) as pool:
            double.release.clear()
            task = pool.submit(client.post, URL, json=batch("text"))
            assert double.entered.wait(5)
            reservation = client.post(VOICE, json=PREPARE).json()
            session_id = UUID(reservation["voice_session_id"])
            repo = PostgresVoice(Database(database, 5), 30)
            binding = Binding(session_id, 1)
            assert asyncio.run(repo.claim(binding)) is None
            double.release.set()
            assert task.result().status_code == 200
        assert client.post(VOICE, json=PREPARE).json() == reservation
        assert (
            client.post(VOICE, json=PREPARE | {"lesson_id": "other"}).status_code == 409
        )
        assert client.post(URL, json=batch("blocked")).status_code == 409
        path = f"{VOICE}/{session_id}"
        assert client.get(path, headers={"X-Student-ID": "B"}).status_code == 404
        assert client.get(path).json()["timer"] is None
        permit = {
            "lesson_id": "lesson",
            "operation_id": "p",
            "connection_epoch": 1,
            "action": "permit_start",
        }
        assert client.post(path + "/control", json=permit).status_code == 409
        for invalid in [Binding(uuid4(), 1), Binding(session_id, 2)]:
            with pytest.raises(VoiceConflict):
                asyncio.run(repo.claim(invalid))

        async def dispatch():
            return await asyncio.gather(
                repo.claim(binding), repo.claim(binding), return_exceptions=True
            )

        results = asyncio.run(dispatch())
        assert sum(isinstance(item, VoiceConflict) for item in results) == 1
        assert client.get(path).json()["status"] == "connecting"
        reset = permit | {
            "action": "reset",
            "connection_epoch": 2,
            "operation_id": "reset",
            "recovery_deadline": (datetime.now(UTC) + timedelta(seconds=60))
            .isoformat()
            .replace("+00:00", "Z"),
        }
        assert client.post(path + "/control", json=reset).status_code == 200
        resume = PREPARE | {
            "request_id": "resume",
            "intent": "resume",
            "connection_epoch": 3,
        }
        assert client.post(VOICE, json=resume).json() == reservation | {
            "request_id": "resume",
            "connection_epoch": 3,
        }
        assert client.post(path + "/control", json=reset).status_code == 200
        assert client.post(VOICE, json=PREPARE).json() == reservation
        assert client.get(path).json()["connection_epoch"] == 3
        assert client.post(VOICE, json=resume).json()["voice_session_id"] == str(
            session_id
        )
        assert not asyncio.run(repo.pending(Binding(session_id, 3)))
        with pytest.raises(VoiceConflict):
            asyncio.run(repo.claim(Binding(session_id, 3)))
        assert db.execute(
            "SELECT recovery_deadline FROM agent.voice_sessions WHERE id=%s",
            (session_id,),
        ).fetchone() == (datetime.fromisoformat(str(reset["recovery_deadline"])),)
        assert client.post(path + "/control", json=permit).status_code == 409
        stop = {"operation_id": "end", "lesson_id": "lesson", "reason": "user_end"}
        for _ in range(2):
            assert client.post(path + "/end", json=stop).status_code == 202
        assert (
            client.post(path + "/end", json=stop | {"reason": "hard_cap"}).status_code
            == 409
        )
        assert client.get(path).json()["status"] == "finalizing"


def test_expired_reservation_cannot_dispatch_or_block_text(
    db: psycopg.Connection,
    database: str,
    text_env: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOICE_STARTUP_SECONDS", "30")
    double = Controlled()
    with TestClient(
        create_app(core=double, model=double), base_url="https://agent", headers=HEADERS
    ) as client:
        reservation = client.post(VOICE, json=PREPARE).json()
        session_id = UUID(reservation["voice_session_id"])
        repo = PostgresVoice(Database(database, 5), 30)
        binding = Binding(session_id, 1)
        assert asyncio.run(repo.pending(binding))
        db.execute(
            "UPDATE agent.voice_sessions SET startup_deadline=clock_timestamp() WHERE id=%s",
            (session_id,),
        )
        db.commit()
        state = client.get(f"{VOICE}/{session_id}").json()
        assert state["status"] == "failed"
        assert state["termination_reason"] == "startup_failure"
        assert not asyncio.run(repo.pending(binding))
        with pytest.raises(VoiceConflict):
            asyncio.run(repo.claim(binding))
        assert client.post(VOICE, json=PREPARE).json() == reservation
        assert client.post(URL, json=batch("after-expiry")).status_code == 200
