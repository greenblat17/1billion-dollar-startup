"""TG-34. Use only a disposable Room and synthetic input."""

import argparse
import asyncio
import logging
import os
import subprocess
import tempfile
import wave
from contextlib import AsyncExitStack, aclosing
from datetime import timedelta
from pathlib import Path
from time import monotonic
from uuid import uuid4

import aiohttp
from livekit import api, rtc
from livekit.agents import Agent, AgentSession, inference, room_io
from livekit.plugins import elevenlabs, openai, silero, soniox

RATE = 16000
QUESTIONS = (
    ("Milena", "Назови десять городов России и расскажи о каждом."),
    ("Samantha", "Wait, what is the capital of Italy?"),
)


def synthesize(folder: Path, voice: str, question: str) -> bytes:
    path = folder / f"{voice}.wav"
    subprocess.run(
        ["say", "-v", voice, "-o", str(path), "--data-format=LEI16@16000", question],
        check=True,
    )
    with wave.open(str(path)) as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
            raise ValueError("expected 16 kHz mono PCM16")
        pcm = wav.readframes(wav.getnframes())
        if not any(pcm):
            raise ValueError("silent fixture")
        return pcm


async def detect(vad: silero.VAD, pcm: bytes) -> None:
    async with aclosing(vad.stream()) as stream:
        samples = pcm + bytes(2 * RATE)
        stream.push_frame(rtc.AudioFrame(samples, RATE, 1, len(samples) // 2))
        stream.end_input()
        edges = [
            event.type.value
            async for event in stream
            if event.type.value.endswith("_of_speech")
        ]
        print("Silero", edges, flush=True)
        if not edges or edges[0] != "start_of_speech" or edges[-1] != "end_of_speech":
            raise ValueError("speech boundary missing")


async def speak(source: rtc.AudioSource, pcm: bytes) -> None:
    async for frame in frames(pcm):
        await source.capture_frame(frame)
    await source.wait_for_playout()


def pipeline(http: aiohttp.ClientSession) -> AgentSession:
    return AgentSession(
        stt=soniox.STT(
            http_session=http,
            params=soniox.STTOptions(model="stt-rt-v6", language_hints=["ru", "en"]),
        ),
        vad=silero.VAD.load(),
        aec_warmup_duration=0,
        turn_handling={
            "turn_detection": inference.TurnDetector(version="v1-mini"),
            "interruption": {"enabled": True, "mode": "vad"},
            "preemptive_generation": {"enabled": False},
        },
        llm=openai.LLM(
            base_url="https://openrouter.ai/api/v1",
            api_key=os.environ["OPENROUTER_API_KEY"],
            model="openai/gpt-4o-mini",
        ),
        tts=elevenlabs.TTS(http_session=http, model="eleven_turbo_v2_5"),
    )


async def connect(room: rtc.Room, name: str, identity: str) -> None:
    token = (
        api.AccessToken()
        .with_identity(identity)
        .with_ttl(timedelta(minutes=5))
        .with_grants(api.VideoGrants(room_join=True, room=name))
        .to_jwt()
    )
    await room.connect(os.environ["LIVEKIT_URL"], token)
    print("connected", identity, flush=True)


async def silence(mic: rtc.AudioSource, stop: asyncio.Event) -> None:
    while not stop.is_set():
        await mic.capture_frame(rtc.AudioFrame(bytes(640), RATE, 1, 320))


async def receive(track: rtc.Track, audio: bytearray, audible: asyncio.Event) -> None:
    async with aclosing(
        rtc.AudioStream(track, sample_rate=RATE, num_channels=1)
    ) as stream:
        async for event in stream:
            audio.extend(event.frame.data.cast("B"))
            if max(map(abs, event.frame.data), default=0) > 300:
                audible.set()


async def frames(pcm: bytes):
    for offset in range(0, len(pcm), 640):
        chunk = pcm[offset : offset + 640]
        yield rtc.AudioFrame(chunk, RATE, 1, len(chunk) // 2)


async def conversation(
    agent: rtc.Room,
    student: rtc.Room,
    mic: rtc.AudioSource,
    questions: list[bytes],
    folder: Path,
    output: Path,
    controlled: bool,
) -> None:
    replies = asyncio.Queue()
    tracks = asyncio.Queue()
    audible = asyncio.Event()
    audio = bytearray()

    @student.on("track_subscribed")
    def subscribed(track, publication, participant):
        if participant.identity == "agent" and track.kind == rtc.TrackKind.KIND_AUDIO:
            tracks.put_nowait(track)

    async with AsyncExitStack() as stack:
        if controlled:
            answer = (
                "Москва, Санкт-Петербург, Екатеринбург, Новосибирск, Казань и Самара."
            )
            ru = synthesize(folder, "Milena", answer)
            en = synthesize(folder, "Samantha", "Rome.")
            session = AgentSession(
                vad=silero.VAD.load(),
                aec_warmup_duration=0,
                turn_handling={
                    "turn_detection": "vad",
                    "interruption": {"enabled": True, "mode": "vad"},
                },
            )
        else:
            http = await stack.enter_async_context(aiohttp.ClientSession())
            session = pipeline(http)
        stack.push_async_callback(session.aclose)
        turns = asyncio.Queue()

        @session.on("user_state_changed")
        def changed(event):
            print("user", event.new_state, flush=True)
            if event.old_state == "speaking" and event.new_state == "listening":
                turns.put_nowait(True)

        @session.on("conversation_item_added")
        def committed(event):
            item = event.item
            if item.type == "message":
                print(
                    item.role,
                    item.text_content,
                    "interrupted",
                    item.interrupted,
                    flush=True,
                )
                if item.role == "assistant":
                    replies.put_nowait(item)

        @session.on("user_input_transcribed")
        def transcript(event):
            if event.is_final:
                print("STT", event.language, event.transcript, flush=True)

        await session.start(
            agent=Agent(
                instructions="Answer in the language of the latest question. Give one sentence per city. For a capital give just the name."
            ),
            room=agent,
            room_options=room_io.RoomOptions(
                participant_identity="student", text_input=False, text_output=False
            ),
        )
        track = await tracks.get()
        async with asyncio.TaskGroup() as group:
            reader = group.create_task(receive(track, audio, audible))
            await speak(mic, questions[0])
            end = monotonic()
            stop = asyncio.Event()
            gap = group.create_task(silence(mic, stop))
            if controlled:
                await turns.get()
                await asyncio.sleep(0.7)
                session.say(answer, audio=frames(ru))
            await audible.wait()
            print(
                "RU end to received audio ms",
                round(1000 * (monotonic() - end)),
                flush=True,
            )
            await asyncio.sleep(0.8)
            if session.agent_state != "speaking":
                raise RuntimeError("no ongoing speech to interrupt")
            print("EN onset during speech", flush=True)
            stop.set()
            await gap
            stop.clear()
            await speak(mic, questions[1])
            tail = group.create_task(silence(mic, stop))
            if controlled:
                await turns.get()
                await asyncio.sleep(0.7)
                audible.clear()
                session.say("Rome.", audio=frames(en))
                await audible.wait()
                print("second audio received", flush=True)
            first = await replies.get()
            second = await replies.get()
            interrupted = first.interrupted and not second.interrupted
            print("interruption observed", interrupted, flush=True)
            await asyncio.sleep(0.5)
            stop.set()
            await tail
            reader.cancel()
        with output.open("xb") as file, wave.open(file, "wb") as wav:
            wav.setparams((1, 2, RATE, 0, "NONE", ""))
            wav.writeframes(audio)
        await asyncio.to_thread(subprocess.run, ["afplay", str(output)], check=True)
        print("afplay completed", flush=True)
        if not interrupted:
            raise RuntimeError("interruption not confirmed")


async def run(mode: str, recording: Path | None) -> None:
    with tempfile.TemporaryDirectory() as folder:
        questions = [synthesize(Path(folder), *q) for q in QUESTIONS]
        print("fixture samples", [len(q) // 2 for q in questions], flush=True)
        if mode == "fixtures":
            async with aclosing(rtc.AudioSource(RATE, 1, queue_size_ms=40)) as source:
                local = rtc.LocalAudioTrack.create_audio_track("probe", source)
                local.mute()
                print("local muted", local.muted)
                local.unmute()
                print("local muted", local.muted)
                vad = silero.VAD.load()
                for pcm in questions:
                    await detect(vad, pcm)
                    await speak(source, pcm)
            return
        required = ["LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"]
        if mode == "voice":
            required.extend(["SONIOX_API_KEY", "OPENROUTER_API_KEY", "ELEVEN_API_KEY"])
        missing = [key for key in required if not os.getenv(key)]
        if missing:
            raise SystemExit("Missing " + ", ".join(missing))
        agent, student = rtc.Room(), rtc.Room()
        name = "tg34-" + uuid4().hex
        signals = {
            key: asyncio.Event()
            for key in (
                "track_subscribed",
                "track_muted",
                "track_unmuted",
                "participant_disconnected",
            )
        }
        for key, signal in signals.items():
            agent.on(key, lambda *args, signal=signal: signal.set())
        async with AsyncExitStack() as stack:
            for room, identity in [(agent, "agent"), (student, "student")]:
                stack.push_async_callback(room.disconnect)
                await connect(room, name, identity)
            mic = rtc.AudioSource(RATE, 1, queue_size_ms=40)
            stack.push_async_callback(mic.aclose)
            track = rtc.LocalAudioTrack.create_audio_track("mic", mic)
            await student.local_participant.publish_track(
                track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
            )
            for key, action in [
                ("track_subscribed", None),
                ("track_muted", track.mute),
                ("track_unmuted", track.unmute),
            ]:
                if action:
                    action()
                await signals[key].wait()
                print(key, flush=True)
            if mode in ("voice", "controlled"):
                await conversation(
                    agent,
                    student,
                    mic,
                    questions,
                    Path(folder),
                    recording or Path(folder) / "received.wav",
                    mode == "controlled",
                )
            await student.disconnect()
            await signals["participant_disconnected"].wait()
            print("participant_disconnected", flush=True)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["fixtures", "sdk", "controlled", "voice"])
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    try:
        async with asyncio.timeout(100):
            await run(args.mode, args.record)
    except (
        rtc.ConnectError,
        TimeoutError,
        ValueError,
        RuntimeError,
        OSError,
        subprocess.CalledProcessError,
        ExceptionGroup,
    ) as error:
        if isinstance(error, ExceptionGroup):
            print("task errors", [type(e).__name__ for e in error.exceptions])
        print("incomplete", type(error).__name__)
        raise SystemExit(2) from None


if __name__ == "__main__":
    asyncio.run(main())
