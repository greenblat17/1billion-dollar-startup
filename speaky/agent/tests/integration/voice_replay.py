"""Reopen the TG-38 database and compare both HTTPS services to the saved rows."""

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from uuid import UUID

import httpx2

from speaky_agent.domain.ids import StudentID
from speaky_agent.infrastructure.clients.speaky_core.voice import VoiceCore
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.voice import PostgresVoice

from .voice_lifecycle import login


async def replay(snapshot: Path) -> None:
    repo = PostgresVoice(Database(os.environ["DATABASE_URL"], 5), 30)
    records = snapshot.read_text().splitlines()
    assert records
    for line in records:
        row = json.loads(line)
        student = StudentID(row["student"])
        result = await repo.result(student, UUID(row["session"]))
        assert result.lesson_id == row["lesson"]
        assert (
            row["result"]["result_id"]
            == row["session"]
            == row["result"]["voice_session_id"]
        )
        assert (
            str(result.conversation_id)
            == row["conversation"]
            == row["result"]["conversation_id"]
        )
        assert row["result"]["termination_reason"] == result.termination_reason
        assert (
            result.transcript_to_sequence_no
            == row["cutoff"]
            == row["result"]["transcript_to_sequence_no"]
        )
        assert (
            result.transcript_complete
            == row["complete"]
            == row["result"]["transcript_complete"]
        )
        assert result.duration_seconds == row["elapsed_ms"] // 1000 == row["duration"]
        headers = {"X-Correlation-ID": "replay", "X-Student-ID": student}
        async with httpx2.AsyncClient() as client:
            response = await client.get(
                f"{os.environ['AGENT_BASE_URL']}/internal/agent/v1/conversations/{result.conversation_id}/history",
                params={
                    "after_sequence_no": 0,
                    "to_sequence_no": result.transcript_to_sequence_no,
                },
                headers=headers
                | {"Authorization": "Bearer " + os.environ["CORE_TO_AGENT_TOKEN"]},
            )
            assert response.status_code == 200
            history = response.json()
            assert (
                history["transcript_complete"] == row["complete"]
                and not history["has_more"]
            )
            assert history["conversation_id"] == row["conversation"]
            assert history["to_sequence_no"] == row["cutoff"]
            for item, stored in zip(history["messages"], row["messages"], strict=True):
                assert item["text"] == stored.pop("body")
                assert stored.pop("session_id") == row["session"]
                assert all(
                    item[key] == value
                    for key, value in stored.items()
                    if key != "occurred_at"
                )
                assert item["occurred_at"].endswith("Z")
                assert datetime.fromisoformat(
                    item["occurred_at"]
                ) == datetime.fromisoformat(stored["occurred_at"])
            public = await client.get(
                "https://"
                + os.environ["CORE_VOICE_ADDR"]
                + "/v1/lessons/"
                + result.lesson_id,
                headers={
                    "X-Telegram-Init-Data": login({"one": 381, "two": 382}[student])
                },
            )
            assert public.status_code == 200
            assert public.json()["status"] == row["status"]
            assert public.json()["revision"] == row["revision"]
            assert (
                public.json()["completion"]["duration_seconds"]
                == result.duration_seconds
            )

        async with httpx2.AsyncClient(
            base_url=os.environ["CORE_URL"],
            headers={"Authorization": "Bearer " + os.environ["AGENT_TO_CORE_TOKEN"]},
        ) as client:
            await VoiceCore(client).deliver(result)
            conflict = await client.post(
                "/internal/core/v1/lesson-results",
                headers=headers,
                json=row["result"] | {"transcript_complete": not row["complete"]},
            )
            assert conflict.status_code == 409
            print(
                "restart",
                result.lesson_id,
                result.session_id,
                "history",
                len(history["messages"]),
                "replay ACK matched, changed payload",
                conflict.status_code,
                flush=True,
            )


if __name__ == "__main__":
    asyncio.run(replay(Path(sys.argv[1])))
