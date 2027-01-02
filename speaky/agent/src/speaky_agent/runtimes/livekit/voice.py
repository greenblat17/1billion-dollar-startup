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
    ConversationItemAddedEvent,
    JobContext,
    UserInputTranscribedEvent,
    inference,
    room_io,
)
from livekit.agents.voice.io import PlaybackFinishedEvent
from livekit.agents.voice.transcription import TranscriptSynchronizer
from livekit.plugins import elevenlabs, openai, silero, soniox

from speaky_agent.domain.voice import (
    Binding,
    FluencyEvidence,
    UnknownEvidence,
    VoiceConflict,
    VoiceMessage,
)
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


MAX_PENDING_MESSAGES = 64


class VoiceAdapter:
    def __init__(
        self,
        ctx: JobContext,
        binding: Binding,
        session: AgentSession[None],
        evidence: Callable[[str], FluencyEvidence] | None,
    ):
        self.ctx = ctx
        self.binding = binding
        self.session = session
        self.evidence = evidence
        self.pending: list[VoiceMessage] = []
        self.incomplete = False
        self.awaiting_commit = False
        self.sync: TranscriptSynchronizer | None = None
        self.playback: PlaybackFinishedEvent | None = None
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
        events(self.session).on("conversation_item_added", self._committed)
        events(self.session).on("user_input_transcribed", self._transcribed)
        events(self.session).on("user_transcription_timeout", self._missed)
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
            if (
                self.awaiting_commit
                or self.session.user_state == "speaking"
                or self.session.agent_state == "speaking"
            ):
                self.incomplete = True
            self.session.input.set_audio_enabled(False)
            self.session.output.set_audio_enabled(False)
            self.session.interrupt(force=True)

    def enable(self, *, greet: bool) -> None:
        self._running = True
        self.session.output.set_audio_enabled(True)
        if self.sync is None:
            output = self.session.output
            assert output.audio is not None
            self.sync = TranscriptSynchronizer(
                next_in_chain_audio=output.audio, next_in_chain_text=None
            )
            output.audio = self.sync.audio_output
            output.transcription = self.sync.text_output
            events(output.audio).on("playback_finished", self._played)
        self.session.input.set_audio_enabled(True)
        if greet:
            self.session.say("Привет! Я Саша. Давай поговорим.")

    def _transcribed(self, event: UserInputTranscribedEvent) -> None:
        if event.transcript:
            self.awaiting_commit = True

    def _missed(self) -> None:
        self.incomplete = True

    def _played(self, event: PlaybackFinishedEvent) -> None:
        self.playback = event
        if event.interrupted:
            self.incomplete = True

    def _committed(self, event: ConversationItemAddedEvent) -> None:
        item = event.item
        if item.type != "message" or item.role not in ("user", "assistant"):
            return
        if len(self.pending) >= MAX_PENDING_MESSAGES:
            self.incomplete = True
            self.closed.set()
            return
        started = item.metrics.get("started_speaking_at")
        occurred = datetime.fromtimestamp(started, UTC) if started is not None else None
        text = item.text_content or ""
        if item.role == "user":
            self.awaiting_commit = False
            try:
                evidence = (
                    self.evidence(item.id) if self.evidence else UnknownEvidence()
                )
            except ValueError:
                evidence = UnknownEvidence(reason="unreliable")
            message = VoiceMessage(
                item.id, "user", text, occurred, stt="final", fluency_evidence=evidence
            )
        else:
            playback, self.playback = self.playback, None
            interrupted = item.interrupted or bool(playback and playback.interrupted)
            if not playback or playback.playback_position <= 0:
                message = VoiceMessage(item.id, "assistant", "", occurred, interrupted)
            elif interrupted:
                prefix = (
                    playback.synchronized_transcript if playback.interrupted else None
                )
                message = VoiceMessage(
                    item.id, "assistant", prefix or "", occurred, True, "partial"
                )
            else:
                message = VoiceMessage(
                    item.id, "assistant", text, occurred, False, "delivered"
                )
        self.pending.append(message)

    async def close(self) -> None:
        try:
            self.pause()
            await self.session.aclose()
        finally:
            try:
                if self.sync:
                    await self.sync.aclose()
            finally:
                await self.ctx.room.disconnect()
