"""Opt-in real service test. Run verification/voice/lifecycle.sh on macOS."""

import asyncio
import hashlib
import hmac
import json
import os
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import UUID, uuid4

import httpx2
import pytest
from livekit import api, rtc
from livekit.agents import (
    AgentServer,
    AgentSession,
    ConversationItemAddedEvent,
    JobContext,
    JobExecutorType,
)
from livekit.plugins import silero

from speaky_agent.domain.ids import MessageID, RequestID, StudentID, UpdateID
from speaky_agent.domain.turn import Claim, Start, Turn, TurnError
from speaky_agent.domain.voice import FluencyEvidence, ReliableTimings, UnknownEvidence
from speaky_agent.infrastructure.clients.speaky_core.voice import VoiceCore
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.turn import PostgresTurnRepository
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.runtimes.livekit.dto.config import WorkerSettings
from speaky_agent.runtimes.livekit.voice import events
from speaky_agent.runtimes.voice import VoiceWorker
from speaky_agent.worker import register

from .voice_room import (
    CITIES,
    EN,
    HELLO,
    RATE,
    ROME,
    RU,
    FixtureAgent,
    FixtureLLM,
    FixtureSTT,
    FixtureTTS,
    collect,
    correlation,
    speak,
    synthesize,
    wait_for,
)


def login(user: int) -> str:
    fields = dict(auth_date=str(int(time.time())), user=json.dumps({"id": user}))
    key = hmac.digest(
        b"WebAppData", os.environ["TELEGRAM_BOT_TOKEN"].encode(), "sha256"
    )
    body = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    return urlencode(
        fields | {"hash": hmac.new(key, body.encode(), hashlib.sha256).hexdigest()}
    )


async def exercise(lesson: str, user: int, audio: dict[str, bytes]) -> None:
    config = WorkerSettings.model_validate({})
    repo = PostgresVoice(Database(os.environ["DATABASE_URL"], 5), 30)
    server = AgentServer(
        job_executor_type=JobExecutorType.THREAD,
        num_idle_processes=0,
        port=0,
        host="127.0.0.1",
    )
    registered = asyncio.Event()
    committed: list[str] = []
    annotations: dict[str, FluencyEvidence] = {}
    fixture_evidence: tuple[FluencyEvidence, ...] = (
        ReliableTimings("audio_alignment", 1320, (210, 115)),
        UnknownEvidence("vad", "unreliable"),
    )

    def observe(event: ConversationItemAddedEvent) -> None:
        item = event.item
        if item.type == "message" and item.role in ("user", "assistant"):
            committed.append(item.id)
            print(
                "committed",
                item.id,
                item.role,
                item.interrupted,
                item.text_content,
                flush=True,
            )
            if item.role == "user" and lesson == "two":
                annotations[item.id] = fixture_evidence[len(annotations)]

    def evidence(message_id: str) -> FluencyEvidence:
        return annotations.get(message_id, UnknownEvidence())

    failures: list[BaseException] = []
    sessions: list[AgentSession[None]] = []
    acks: list[bytes] = []
    allow = threading.Event()

    async def lost(response: httpx2.Response) -> None:
        if (
            response.request.url.path.endswith("/started")
            and response.status_code == 200
        ):
            acks.append(await response.aread())
            if len(acks) == 1:
                raise httpx2.ReadTimeout("drop committed response")
            assert await asyncio.to_thread(allow.wait, 15)

    def session() -> AgentSession[None]:
        current = AgentSession[None](
            stt=FixtureSTT(audio),
            llm=FixtureLLM(),
            tts=FixtureTTS(),
            vad=silero.VAD.load(min_silence_duration=0.8),
            aec_warmup_duration=0,
            turn_handling={
                "turn_detection": "vad",
                "interruption": {"enabled": True, "mode": "vad"},
                "preemptive_generation": {"enabled": False},
            },
        )
        events(current).on("conversation_item_added", observe)
        sessions.append(current)
        return current

    async def job(ctx: JobContext) -> None:
        try:
            async with httpx2.AsyncClient(
                base_url=config.core_url,
                headers={
                    "Authorization": "Bearer "
                    + config.agent_to_core_token.get_secret_value()
                },
                event_hooks={"response": [lost]},
            ) as client:
                await VoiceWorker(
                    config,
                    repo,
                    VoiceCore(client),
                    session,
                    lambda prompt: FixtureAgent.create(prompt, audio),
                    evidence if lesson == "two" else None,
                ).run(ctx)
        except BaseException as exc:
            failures.append(exc)
            print("worker failed", type(exc).__name__, flush=True)
        finally:
            ctx.shutdown()

    register(server, job, repo, config.livekit_agent_name)
    events(server).on("worker_registered", registered.set)
    runner = asyncio.create_task(server.run(devmode=True))
    tasks: list[asyncio.Task[None]] = []
    received = bytearray()
    clients: list[rtc.Room] = []
    microphones: list[rtc.AudioSource] = []

    async def connect(
        token: str,
    ) -> tuple[rtc.Room, rtc.AudioSource, rtc.LocalAudioTrack]:
        room = rtc.Room()
        clients.append(room)

        def subscribed(track: rtc.Track) -> None:
            tasks.append(asyncio.create_task(collect(track, received)))

        events(room).on("track_subscribed", subscribed)
        await room.connect(os.environ["LIVEKIT_URL"], token)
        mic = rtc.AudioSource(RATE, 1, queue_size_ms=100)
        microphones.append(mic)
        track = rtc.LocalAudioTrack.create_audio_track("mic", mic)
        await room.local_participant.publish_track(
            track,
            rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE),
        )
        return room, mic, track

    async with httpx2.AsyncClient(
        base_url="https://" + os.environ["CORE_VOICE_ADDR"],
        headers={"X-Telegram-Init-Data": login(user)},
        timeout=12,
    ) as public:
        path = "/v1/lessons/" + lesson

        async def post(
            action: str, body: Mapping[str, object], key: str = ""
        ) -> dict[str, Any]:
            response = await public.post(
                path + "/" + action,
                json=body,
                headers={"Idempotency-Key": key or uuid4().hex},
            )
            assert response.status_code in (200, 202), (
                action,
                response.status_code,
                response.text,
            )
            return response.json()

        async def until(
            check: Callable[[dict[str, Any]], bool], timeout: int = 20
        ) -> dict[str, Any]:
            end = time.monotonic() + timeout
            while True:
                if failures:
                    raise failures[0]
                reply = await public.get(path)
                assert reply.status_code == 200, reply.status_code
                snap = reply.json()
                if check(snap):
                    return snap
                assert time.monotonic() < end, snap
                await asyncio.sleep(0.2)

        try:
            await wait_for(registered.is_set)
            join = await post("join", {"intent": "join"})
            sid = UUID(join["voice_session_id"])
            student = StudentID(lesson)
            first = await repo.get(student, sid)
            turns = PostgresTurnRepository(repo.database, 20)
            turn = Turn(
                RequestID(uuid4().hex),
                student,
                Start(UpdateID(lesson), MessageID(lesson)),
            )
            assert await turns.admit(turn) is TurnError.BUSY
            async with api.LiveKitAPI() as lk:
                rooms = await lk.room.list_rooms(
                    api.ListRoomsRequest(names=[join["connection"]["room_name"]])
                )
                assert rooms.rooms[0].departure_timeout > 60
                print(
                    "LiveKit departure timeout",
                    rooms.rooms[0].departure_timeout,
                    flush=True,
                )
            room, mic, track = await connect(join["connection"]["participant_token"])
            pending = await until(lambda s: s["voice_session"]["agent_ready"])
            assert pending["started_at"] is None and pending["timer"] is None
            ready = dict(voice_session_id=str(sid), connection_epoch=1, ready=True)
            await post("ready", ready, "ready")
            await wait_for(lambda: len(acks) == 2 or bool(failures))
            if failures:
                raise failures[0]
            before = await until(lambda s: s["started_at"] is not None)
            await speak(mic, audio[EN])
            peak = max(map(abs, memoryview(bytes(received)).cast("h")), default=0)
            assert (
                acks[0] == acks[1]
                and before["timer"] is None
                and peak < 32
                and len(received) > RATE
            )
            print(
                "AC1",
                lesson,
                sid,
                first.conversation_id,
                "agent only -> scheduled, committed ACK dropped, replay matched, pre-ACK peak",
                peak,
                flush=True,
            )
            allow.set()
            await post("ready", ready, "ready")
            started = await until(
                lambda s: s["timer"] and s["timer"]["elapsed_ms"] > 3500
            )
            track.mute()
            muted = await until(
                lambda s: s["timer"]
                and s["timer"]["elapsed_ms"] > started["timer"]["elapsed_ms"] + 600
            )
            assert muted["voice_session"]["connection_epoch"] == 1
            assert muted["timer"]["running"] and muted["voice_session"]["agent_ready"]
            print(
                "mute kept epoch 1, elapsed", muted["timer"]["elapsed_ms"], flush=True
            )
            track.unmute()
            assert correlation(bytes(received), audio[HELLO]) > 0.05
            if lesson == "two":
                await speak(mic, audio[RU])
                await wait_for(lambda: sessions[0].agent_state == "speaking")
                await wait_for(
                    lambda: correlation(bytes(received), audio[CITIES]) > 0.05
                )
                await asyncio.sleep(1)
            await speak(mic, audio[EN])
            await wait_for(lambda: correlation(bytes(received), audio[ROME]) > 0.05)
            await asyncio.sleep(1)
            disconnected_at = time.monotonic()
            await room.disconnect()
            paused = await until(
                lambda s: s["voice_session"]
                and s["voice_session"]["connection_epoch"] == 2
                and s["timer"]
                and not s["timer"]["running"]
            )
            elapsed = paused["timer"]["elapsed_ms"]
            deadline = paused["voice_session"]["recovery_deadline"]
            assert deadline and paused["started_at"] == before["started_at"]
            await asyncio.sleep(3.2)
            frozen = await until(lambda s: s["timer"] is not None)
            assert (
                frozen["timer"]["elapsed_ms"] == elapsed
                and not frozen["timer"]["running"]
            )
            print("pause", elapsed, "deadline", deadline, flush=True)
            if lesson == "one":
                resume = await post("join", {"intent": "resume"})
                assert resume["connection_epoch"] == 3 and resume[
                    "voice_session_id"
                ] == str(sid)
                assert (
                    resume["lesson"]["voice_session"]["recovery_deadline"] == deadline
                )
                room, mic, _ = await connect(resume["connection"]["participant_token"])
                await post("ready", ready | {"connection_epoch": 3})
                active = await until(lambda s: s["timer"] and s["timer"]["running"])
                assert (
                    active["started_at"] == before["started_at"]
                    and active["timer"]["elapsed_ms"] >= elapsed
                )
                assert (
                    await repo.get(student, sid)
                ).conversation_id == first.conversation_id
                start = len(received)
                await speak(mic, audio[EN])
                await wait_for(
                    lambda: correlation(bytes(received[start:]), audio[ROME]) > 0.05
                )
                print(
                    "AC2 continued epoch 3, elapsed",
                    active["timer"]["elapsed_ms"],
                    "received Rome after rejoin",
                    flush=True,
                )
                await wait_for(lambda: len(committed) == 5)
                accepted = await post("end", {"voice_session_id": "obsolete"})
                assert (
                    accepted["lesson"]["stop_intent"]["id"]
                    == accepted["stop_intent_id"]
                )
                reason, outcome = "user_end", "ended_early"
            else:
                reason, outcome = "reconnect_timeout", "interrupted"
            final = await until(lambda s: s["status"] == outcome, 75)
            assert (
                final["timer"] is None
                and final["completion"]
                and final["started_at"] == before["started_at"]
            )
            assert len(sessions) == 1
            assert not failures
            result = await repo.result(student, sid)
            assert result.conversation_id == first.conversation_id
            assert result.termination_reason == reason
            assert result.duration_seconds == final["completion"]["duration_seconds"]
            assert result.duration_seconds >= elapsed // 1000
            print("Agent result", result, flush=True)
            history = await repo.history(
                student, first.conversation_id, 0, result.transcript_to_sequence_no
            )
            print("saved", history, flush=True)
            assert [m.message_id for m in history.messages] == committed
            assert all(
                m.conversation_id == result.conversation_id
                and m.workflow_stage == result.end_stage
                for m in history.messages
            )
            assert all(
                a.sequence_no < b.sequence_no
                for a, b in zip(history.messages, history.messages[1:])
            )
            assert (
                result.transcript_complete
                == history.transcript_complete
                == (lesson == "one")
            )
            assert (
                not history.has_more
                and history.messages[-1].sequence_no == result.transcript_to_sequence_no
            )
            lines = [m.text for m in history.messages]
            assert lines.count(HELLO) == 1 and EN in lines and ROME in lines
            assert all(
                m.message_id and m.occurred_at and m.occurred_at.tzinfo
                for m in history.messages
            )
            assert len({m.message_id for m in history.messages}) == len(lines)
            assert [m.role for m in history.messages] == [
                "assistant",
                "user",
                "assistant",
                "user",
                "assistant",
            ]
            assert all(
                m.fluency_evidence == evidence(m.message_id) for m in history.messages
            )
            if lesson == "two":
                assert (
                    tuple(
                        m.fluency_evidence for m in history.messages if m.role == "user"
                    )
                    == fixture_evidence
                )
                cut = history.messages[2]
                assert cut.interrupted and cut.playout == "partial"
                assert cut.text and CITIES.startswith(cut.text) and cut.text != CITIES
                assert lines[1] == RU and lines[3:] == [EN, ROME]
            else:
                assert lines == [HELLO, EN, ROME, EN, ROME]
            assert len(acks) == 2
            if lesson == "one":
                repeated = await post("end", {})
                assert (
                    repeated["completion"] == final["completion"]
                    and repeated["revision"] == final["revision"]
                )
            async with api.LiveKitAPI() as lk:
                async with asyncio.timeout(10):
                    while (
                        await lk.room.list_rooms(
                            api.ListRoomsRequest(
                                names=[join["connection"]["room_name"]]
                            )
                        )
                    ).rooms:
                        await asyncio.sleep(0.2)
            assert not room.isconnected()
            if lesson == "two":
                duration = time.monotonic() - disconnected_at
                assert duration >= 60
                print("seconds since disconnect", duration, flush=True)
            claim = await turns.admit(turn)
            assert isinstance(claim, Claim)
            await turns.fail(claim)
            print(
                "AC3" if lesson == "one" else "AC4",
                final["status"],
                final["completion"],
                "room closed, text turn admitted",
                flush=True,
            )
        finally:
            allow.set()
            for room in clients:
                await room.disconnect()
            for mic in microphones:
                await mic.aclose()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await server.aclose()
            await runner


@pytest.mark.parametrize(("lesson", "user"), [("one", 381), ("two", 382)])
def test_lifecycle(lesson: str, user: int, tmp_path: Path) -> None:
    audio = {line: synthesize(tmp_path, line) for line in (HELLO, EN, RU, ROME, CITIES)}
    asyncio.run(exercise(lesson, user, audio))
