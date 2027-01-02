import asyncio
from collections.abc import Callable
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from typing import Protocol

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentSession,
    AutoSubscribe,
    JobContext,
    inference,
    room_io,
)
from livekit.plugins import elevenlabs, openai, silero, soniox

from speaky_agent.domain.voice import Binding, VoiceConflict, VoiceMessage
from speaky_agent.runtimes.livekit.dto.config import Providers


def pipeline(config: Providers, stack: AsyncExitStack) -> AgentSession[None]:
    stt = soniox.STT(
        api_key=config.soniox_api_key.get_secret_value(),
        params=soniox.STTOptions(
            model=config.voice_stt_model, language_hints=["ru", "en"]
        ),
    )
    stack.push_async_callback(stt.aclose)
    llm = openai.LLM(
        base_url="https://openrouter.ai/api/v1",
        api_key=config.openrouter_api_key.get_secret_value(),
        model=config.agent_model,
    )
    stack.push_async_callback(llm.aclose)
    tts = elevenlabs.TTS(
        api_key=config.eleven_api_key.get_secret_value(),
        model=config.voice_tts_model,
        voice_id=config.voice_tts_voice_id,
    )
    stack.push_async_callback(tts.aclose)
    return AgentSession[None](
        stt=stt,
        vad=silero.VAD.load(),
        turn_handling={
            "turn_detection": inference.TurnDetector(version="v1-mini"),
            "interruption": {"enabled": True, "mode": "vad"},
            "preemptive_generation": {"enabled": False},
        },
        llm=llm,
        tts=tts,
    )


class Events[Event](Protocol):
    def on(self, event: Event, callback: Callable[..., None]) -> object: ...


def events[Event](source: Events[Event]) -> Events[Event]:
    return source


class StartSession(Protocol):
    async def start(
        self,
        *,
        agent: Agent,
        room: rtc.Room,
        record: bool,
        session_host: bool,
        room_options: room_io.RoomOptions,
    ) -> None: ...


class VoiceAdapter:
    def __init__(self, ctx: JobContext, binding: Binding, session: AgentSession[None]):
        self.ctx = ctx
        self.binding = binding
        self.session = session
        self.closed = asyncio.Event()
        self.lost = asyncio.Event()
        self._running = False

    @property
    def connected(self) -> bool:
        output = self.session.room_io.subscribed_fut
        if (
            output is None
            or not output.done()
            or output.cancelled()
            or output.exception() is not None
        ):
            return False
        participant = self.ctx.room.remote_participants.get(
            self.binding.participant_identity
        )
        return bool(
            participant
            and any(
                pub.source == rtc.TrackSource.SOURCE_MICROPHONE
                and isinstance(pub.track, rtc.RemoteAudioTrack)
                for pub in participant.track_publications.values()
            )
        )

    def _subscribe(
        self, pub: rtc.RemoteTrackPublication, participant: rtc.RemoteParticipant
    ) -> None:
        if (
            participant.identity == self.binding.participant_identity
            and pub.source == rtc.TrackSource.SOURCE_MICROPHONE
        ):
            pub.set_subscribed(True)

    def _unsubscribe(
        self,
        track: rtc.Track,
        pub: rtc.RemoteTrackPublication,
        participant: rtc.RemoteParticipant,
    ) -> None:
        if (
            participant.identity == self.binding.participant_identity
            and pub.source == rtc.TrackSource.SOURCE_MICROPHONE
        ):
            self._loss()

    def _disconnect(self, participant: rtc.RemoteParticipant) -> None:
        if participant.identity == self.binding.participant_identity:
            self._loss()

    def _loss(self) -> None:
        self.lost.set()
        self.pause()

    async def start(
        self, instructions: str, agent_factory: Callable[[str], Agent]
    ) -> None:
        room = self.ctx.room
        self.session.input.set_audio_enabled(False)
        self.session.output.set_audio_enabled(False)
        events(self.session).on("close", self.closed.set)
        events(room).on("track_published", self._subscribe)
        events(room).on("track_unsubscribed", self._unsubscribe)
        events(room).on("participant_disconnected", self._disconnect)
        events(room).on("reconnecting", self._loss)
        events(room).on("disconnected", self.closed.set)
        await self.ctx.connect(auto_subscribe=AutoSubscribe.SUBSCRIBE_NONE)
        if room.name != self.binding.room_name:
            raise VoiceConflict()
        identity = self.binding.participant_identity
        room.local_participant.set_track_subscription_permissions(
            allow_all_participants=False,
            participant_permissions=[
                rtc.ParticipantTrackPermission(
                    participant_identity=identity, allow_all=True
                )
            ],
        )
        participant = room.remote_participants.get(identity)
        if participant:
            for pub in participant.track_publications.values():
                self._subscribe(pub, participant)
        await self._start_session(self.session, agent_factory(instructions))

    async def _start_session(self, session: StartSession, agent: Agent) -> None:
        await session.start(
            agent=agent,
            room=self.ctx.room,
            record=False,
            session_host=False,
            room_options=room_io.RoomOptions(
                participant_identity=self.binding.participant_identity,
                close_on_disconnect=False,
                text_input=False,
                text_output=False,
                audio_input=room_io.AudioInputOptions(
                    pre_connect_audio=False, sample_rate=16000
                ),
            ),
        )

    def pause(self) -> None:
        if self._running:
            self._running = False
            self.session.input.set_audio_enabled(False)
            self.session.output.set_audio_enabled(False)
            self.session.interrupt(force=True)

    def enable(self, *, greet: bool) -> None:
        self._running = True
        self.session.output.set_audio_enabled(True)
        self.session.input.set_audio_enabled(True)
        if greet:
            self.session.say("Привет! Я Саша. Давай поговорим.")

    def history(self) -> tuple[VoiceMessage, ...]:
        return tuple(
            VoiceMessage(
                item.id,
                item.role,
                item.text_content or "",
                item.interrupted,
                datetime.fromtimestamp(item.created_at, UTC),
            )
            for item in self.session.history.items
            if item.type == "message" and item.role in ("user", "assistant")
        )

    async def close(self) -> None:
        try:
            self.pause()
            await self.session.aclose()
        finally:
            await self.ctx.room.disconnect()
