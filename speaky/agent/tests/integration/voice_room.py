"""Opt-in controlled LiveKit call. Uses a private DB and only synthetic speech."""

import asyncio
import json
import os
import subprocess
import threading
import wave
from collections.abc import AsyncIterable, Callable
from contextlib import AsyncExitStack, aclosing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

import httpx2
import numpy as np
import psycopg
import pytest
from fastapi.testclient import TestClient
from livekit import api, rtc
from livekit.agents import (
    NOT_GIVEN,
    Agent,
    AgentServer,
    AgentSession,
    APIConnectOptions,
    ConversationItemAddedEvent,
    JobContext,
    JobExecutorType,
    LanguageCode,
    ModelSettings,
    NotGivenOr,
    llm,
    stt,
    tts,
    utils,
)
from livekit.plugins import silero

from speaky_agent.infrastructure.clients.speaky_core.voice import VoiceCore
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.voice import PostgresVoice
from speaky_agent.main import create_app
from speaky_agent.runtimes.livekit.dto.config import WorkerSettings
from speaky_agent.runtimes.livekit.voice import events
from speaky_agent.runtimes.voice import VoiceWorker
from speaky_agent.worker import register

from .helpers import HEADERS, Controlled
from .test_voice import PREPARE, VOICE

RATE = 16000
RU = "Назови десять городов России и расскажи о каждом."
EN = "Wait, what is the capital of Italy?"
CITIES = "Москва, Санкт-Петербург, Екатеринбург, Владивосток, Новосибирск, Казань и другие города России."
ROME = "Rome."
HELLO = "Привет! Я Саша. Давай поговорим."


def synthesize(folder: Path, text: str) -> bytes:
    path = folder / "sample.wav"
    subprocess.run(
        [
            "say",
            "-v",
            "Samantha" if text in (EN, ROME) else "Milena",
            "-o",
            str(path),
            "--data-format=LEI16@16000",
            text,
        ],
        check=True,
    )
    with wave.open(str(path)) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (
            RATE,
            1,
            2,
        )
        return wav.readframes(wav.getnframes())


def correlation(sample: bytes, reference: bytes) -> float:
    x = np.frombuffer(sample, dtype="<i2").astype(float)
    y = np.frombuffer(reference, dtype="<i2").astype(float)
    n = 2 ** (len(x) + len(y)).bit_length()
    product = np.fft.rfft(x, n) * np.fft.rfft(y, n).conj()
    return float(
        np.max(np.fft.irfft(product, n))
        / max(1.0, float(np.linalg.norm(x) * np.linalg.norm(y)))
    )


class FixtureSTT(stt.STT[str]):
    def __init__(self, audio: dict[str, bytes]):
        super().__init__(
            capabilities=stt.STTCapabilities(streaming=False, interim_results=False)
        )
        self.audio = audio

    async def _recognize_impl(
        self,
        buffer: utils.AudioBuffer,
        *,
        language: NotGivenOr[str] = NOT_GIVEN,
        conn_options: APIConnectOptions,
    ) -> stt.SpeechEvent:
        frame = utils.combine_frames(buffer)
        assert frame.sample_rate == RATE
        scores = {
            key: correlation(bytes(frame.data), self.audio[key]) for key in (RU, EN)
        }
        text = max(scores, key=scores.__getitem__)
        print("matched input", scores, flush=True)
        assert scores[text] > 0.12
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[
                stt.SpeechData(
                    language=LanguageCode("ru" if text == RU else "en"), text=text
                )
            ],
        )


class FixtureLLM(llm.LLM[str]):
    def chat(self, **kwargs: Any) -> llm.LLMStream:
        raise AssertionError("Expected fixture node")


class FixtureTTS(tts.TTS[str]):
    def __init__(self) -> None:
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False),
            sample_rate=RATE,
            num_channels=1,
        )

    def synthesize(self, text: str, **kwargs: Any) -> tts.ChunkedStream:
        raise AssertionError("Expected fixture node")


def frames(audio: bytes):
    for i in range(0, len(audio), 640):
        yield rtc.AudioFrame(audio[i : i + 640].ljust(640, b"\x00"), RATE, 1, 320)


class FixtureAgent(Agent):
    audio: dict[str, bytes]

    @classmethod
    def create(cls, instructions: str, audio: dict[str, bytes]) -> "FixtureAgent":
        assert "practice" in instructions
        agent = cls(instructions=instructions)
        agent.audio = audio
        return agent

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> str:
        return {RU: CITIES, EN: ROME}[chat_ctx.messages()[-1].text_content or ""]

    async def tts_node(
        self, text: AsyncIterable[str], model_settings: ModelSettings
    ) -> AsyncIterable[rtc.AudioFrame]:
        line = "".join([part async for part in text]).strip()
        print("synthesis", line, flush=True)
        for frame in frames(self.audio[line]):
            yield frame


async def wait_for(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(25):
        while not check():
            await asyncio.sleep(0.02)


async def speak(source: rtc.AudioSource, audio: bytes) -> None:
    for frame in frames(audio + bytes(RATE * 2)):
        await source.capture_frame(frame)
    await source.wait_for_playout()


async def collect(track: rtc.Track, audio: bytearray) -> None:
    async with aclosing(
        rtc.AudioStream(track, sample_rate=RATE, num_channels=1)
    ) as stream:
        async for event in stream:
            audio.extend(event.frame.data.cast("B"))


async def connect(room: rtc.Room, name: str, identity: str) -> None:
    token = (
        api.AccessToken()
        .with_identity(identity)
        .with_ttl(timedelta(minutes=5))
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=name,
                can_publish=True,
                can_publish_sources=["microphone"],
                can_publish_data=False,
                can_subscribe=True,
            )
        )
        .to_jwt()
    )
    await room.connect(os.environ["LIVEKIT_URL"], token)


async def exercise(
    client: TestClient,
    config: WorkerSettings,
    repo: PostgresVoice,
    audio: dict[str, bytes],
) -> None:
    reservation = client.post(VOICE, json=PREPARE).json()
    path = VOICE + "/" + reservation["voice_session_id"]
    room = reservation["room_name"]
    ack = threading.Event()
    entered = threading.Event()
    ready = threading.Event()
    registered = asyncio.Event()
    messages: list[tuple[str, str | None, bool]] = []
    calls: list[tuple[str, float]] = []
    failures: list[BaseException] = []
    sessions: list[AgentSession[None]] = []

    async def core(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["Authorization"] == "Bearer test-agent"
        assert (
            request.headers["X-Student-ID"] == "A"
            and request.headers["X-Correlation-ID"] == "trace"
        )
        if request.url.path.endswith("/profile"):
            return httpx2.Response(
                200,
                json={
                    "context": {
                        "student_id": "A",
                        "current_cefr": "A1",
                        "goal": {
                            "goal_id": "1",
                            "category_id": "work",
                            "original_text": "practice",
                        },
                    },
                    "profile": {"self_reported_cefr": None, "self_reported_skills": []},
                },
            )
        body = json.loads(request.content)
        assert body["execution"]["execution_id"] == reservation["voice_session_id"]
        action = body.get("action", request.url.path.split("/")[-1])
        calls.append((action, monotonic()))
        result = {"operation_id": body["operation_id"]}
        if action == "agent-ready":
            assert body["ready"] and body["connection_epoch"] == 1
            ready.set()
        elif action == "started":
            assert body["conversation_id"] == reservation["conversation_id"]
            entered.set()
            assert await asyncio.to_thread(ack.wait, 15)
            result.update(
                voice_session_id=body["voice_session_id"],
                connection_epoch=1,
                started_at="2027-01-02T15:00:00Z",
            )
        else:
            result.update(student_id="A", status="completed")
        return httpx2.Response(200, json=result)

    def committed(event: ConversationItemAddedEvent) -> None:
        if event.item.type == "message":
            item = event.item
            messages.append((item.role, item.text_content, item.interrupted))
            print("committed", messages[-1], flush=True)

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
        events(current).on("conversation_item_added", committed)
        sessions.append(current)
        return current

    async def job(ctx: JobContext) -> None:
        try:
            async with httpx2.AsyncClient(
                base_url=config.core_url,
                headers={"Authorization": "Bearer test-agent"},
                transport=httpx2.MockTransport(core),
            ) as http:
                await VoiceWorker(
                    config,
                    repo,
                    VoiceCore(http),
                    session,
                    lambda prompt: FixtureAgent.create(prompt, audio),
                ).run(ctx)
        except BaseException as exc:
            failures.append(exc)
            print("worker failed", type(exc).__name__, flush=True)
        finally:
            ctx.shutdown()

    server = AgentServer(
        job_executor_type=JobExecutorType.THREAD,
        num_idle_processes=0,
        port=0,
        host="127.0.0.1",
    )
    register(server, job, repo, config.livekit_agent_name)
    events(server).on("worker_registered", registered.set)
    runner = asyncio.create_task(server.run(devmode=True))
    student = rtc.Room()
    outsider = rtc.Room()
    mic = rtc.AudioSource(RATE, 1, queue_size_ms=100)
    received = bytearray()
    tasks: list[asyncio.Task[None]] = []
    ages: list[int] = []

    async def sample_timer() -> None:
        while True:
            state = (await asyncio.to_thread(client.get, path)).json()
            timer = state["timer"]
            if timer and timer["running"]:
                ages.append(
                    round(
                        (
                            datetime.now(UTC) - datetime.fromisoformat(timer["as_of"])
                        ).total_seconds()
                        * 1000
                    )
                )
            await asyncio.sleep(0.2)

    def on_track(track: rtc.Track) -> None:
        tasks.append(asyncio.create_task(collect(track, received)))

    events(student).on("track_subscribed", on_track)
    try:
        async with AsyncExitStack() as stack:
            await wait_for(lambda: registered.is_set() or runner.done())
            if runner.done():
                await runner
            livekit = await stack.enter_async_context(api.LiveKitAPI())
            await livekit.room.create_room(api.CreateRoomRequest(name=room))
            metadata = {
                k: reservation[k]
                for k in (
                    "room_name",
                    "voice_session_id",
                    "connection_epoch",
                    "participant_identity",
                )
            }
            start = monotonic()
            await livekit.agent_dispatch.create_dispatch(
                api.CreateAgentDispatchRequest(
                    agent_name=config.livekit_agent_name,
                    room=room,
                    metadata=json.dumps(metadata),
                )
            )
            if os.environ.get("VOICE_CAP_PROBE"):
                await connect(outsider, room, "other")
                await outsider.local_participant.publish_track(
                    rtc.LocalAudioTrack.create_audio_track("mic", mic),
                    rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE),
                )
                await speak(mic, audio[EN])
                await wait_for(
                    lambda: client.get(path).json()["status"] == "failed"
                    or bool(failures)
                )
                if failures:
                    raise failures[0]
                state = client.get(path).json()
                assert (
                    state["termination_reason"] == "hard_cap" and state["timer"] is None
                )
                assert not ready.is_set() and not messages and calls[-1][0] == "release"
                print(
                    "wrong participant: no Ready, speech or timer. hard_cap release_ms",
                    round((calls[-1][1] - calls[0][1]) * 1000),
                    flush=True,
                )
                return
            await connect(student, room, reservation["participant_identity"])
            publication = await student.local_participant.publish_track(
                rtc.LocalAudioTrack.create_audio_track("mic", mic),
                rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE),
            )
            print("mic_ms", round(1000 * (monotonic() - start)), flush=True)
            await wait_for(lambda: ready.is_set() or bool(failures))
            if failures:
                raise failures[0]
            print("ready_ms", round(1000 * (monotonic() - start)), flush=True)
            outsider_audio = bytearray()

            def unexpected(
                track: rtc.Track,
                publication: rtc.RemoteTrackPublication,
                participant: rtc.RemoteParticipant,
            ) -> None:
                if participant.identity != reservation["participant_identity"]:
                    tasks.append(asyncio.create_task(collect(track, outsider_audio)))

            events(outsider).on("track_subscribed", unexpected)
            await connect(outsider, room, "other")
            permit = {
                "operation_id": "p",
                "lesson_id": "lesson",
                "connection_epoch": 1,
                "action": "permit_start",
            }
            assert client.post(path + "/control", json=permit).status_code == 200
            await wait_for(entered.is_set)
            await speak(mic, audio[EN])
            peak = max(map(abs, memoryview(bytes(received)).cast("h")), default=0)
            print("before ACK peak", peak, "samples", len(received) // 2, flush=True)
            assert (
                len(received) > RATE
                and not messages
                and peak < 32
                and client.get(path).json()["timer"] is None
            )
            print("before ACK: silent, timer null", flush=True)
            tasks.append(asyncio.create_task(sample_timer()))
            ack.set()
            await wait_for(
                lambda: bool(failures)
                or len(messages) >= 1
                and max(map(abs, memoryview(bytes(received)).cast("h")), default=0)
                > 200
            )
            if failures:
                raise failures[0]
            assert messages == [("assistant", HELLO, False)]
            assert client.post(path + "/control", json=permit).status_code == 200
            await speak(mic, audio[RU])
            await wait_for(lambda: sessions[0].agent_state == "speaking")
            await asyncio.sleep(0.9)
            await speak(mic, audio[EN])
            await wait_for(lambda: len(messages) >= 5)
            assert len(sessions) == 1
            assert messages[1] == ("user", RU, False) and messages[2][2]
            assert messages[3:] == [("user", EN, False), ("assistant", ROME, False)]
            assert all(
                pub.track is None
                for person in outsider.remote_participants.values()
                if person.identity != reservation["participant_identity"]
                for pub in person.track_publications.values()
            )
            assert not outsider_audio
            assert client.get(path).json()["timer"]["elapsed_ms"] > 0
            print("timer_age_ms", ages, flush=True)
            assert len(ages) >= 3 and min(ages) >= -100
            print("foreign audio bytes", len(outsider_audio), flush=True)
            print(
                "output correlation",
                {
                    line: correlation(bytes(received), audio[line])
                    for line in (HELLO, CITIES, ROME)
                },
                flush=True,
            )
            assert correlation(bytes(received), audio[ROME]) > 0.05
            assert correlation(bytes(received), audio[CITIES]) > 0.05
            stop = monotonic()
            assert (
                client.post(
                    path + "/end",
                    json={
                        "operation_id": "end",
                        "lesson_id": "lesson",
                        "reason": "user_end",
                    },
                ).status_code
                == 202
            )
            await wait_for(
                lambda: client.get(path).json()["status"] == "completed"
                or bool(failures)
            )
            if failures:
                raise failures[0]
            print(
                "stop_ms",
                round(1000 * (monotonic() - stop)),
                "actions_ms",
                [(k, round((t - start) * 1000)) for k, t in calls],
                flush=True,
            )
            assert (
                calls[0][0] == "register"
                and calls[-1][0] == "release"
                and any(k == "renew" for k, _ in calls)
            )
            await student.local_participant.unpublish_track(publication.sid)
    finally:
        ack.set()
        await student.disconnect()
        await outsider.disconnect()
        await mic.aclose()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await server.aclose()
        await runner


@pytest.mark.parametrize("run", range(int(os.environ.get("VOICE_ROOM_RUNS", "1"))))
def test_room(
    run: int,
    db: psycopg.Connection,
    database: str,
    text_env: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    print("run", run, flush=True)
    monkeypatch.setenv("VOICE_STARTUP_SECONDS", "30")
    config = WorkerSettings.model_validate(
        dict(
            livekit_agent_name="tg37-" + uuid4().hex,
            voice_lease_seconds=15,
            voice_renew_seconds=3,
            voice_poll_seconds=0.15,
            voice_hard_cap_seconds=8 if os.environ.get("VOICE_CAP_PROBE") else 90,
        )
    )
    audio = {text: synthesize(tmp_path, text) for text in (HELLO, RU, EN, CITIES, ROME)}
    double = Controlled()
    with TestClient(
        create_app(core=double, model=double), base_url="https://agent", headers=HEADERS
    ) as client:
        asyncio.run(
            exercise(client, config, PostgresVoice(Database(database, 5), 30), audio)
        )
