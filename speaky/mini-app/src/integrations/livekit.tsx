import {
  RoomAudioRenderer,
  RoomContext,
  useVoiceAssistant,
} from "@livekit/components-react";
import {
  ConnectionState,
  createLocalAudioTrack,
  Room,
  RoomEvent,
  Track,
  TrackEvent,
  LogLevel,
  setLogLevel,
  type LocalAudioTrack,
} from "livekit-client";
import type { Connection } from "./core";
import type { Signal, Voice } from "../lesson/coordinator";

setLogLevel(LogLevel.silent);

export class LiveVoice implements Voice {
  private mic?: LocalAudioTrack;
  private current?: Room;
  constructor(private signal: (event: Signal) => void) {}
  async capture() {
    const room = new Room();
    this.current = room;
    const track = await createLocalAudioTrack({
      channelCount: 1,
      autoGainControl: true,
      echoCancellation: true,
      noiseSuppression: true,
    });
    if (this.current !== room) {
      track.stop();
      return;
    }
    this.mic = track;
    track.once(TrackEvent.Ended, () => {
      if (this.current === room) this.signal("failed");
    });
  }
  async connect({
    server_url,
    participant_token,
    room_name,
  }: Connection["connection"]) {
    const room = this.current;
    const mic = this.mic;
    if (!room || !mic) throw new Error("Missing audio");
    const emit = (event: Signal) => {
      if (this.current === room) this.signal(event);
    };
    room
      .on(RoomEvent.Disconnected, () => emit("failed"))
      .on(RoomEvent.Reconnecting, () => emit("lost"))
      .on(RoomEvent.SignalReconnecting, () => emit("lost"))
      .on(RoomEvent.Reconnected, () => emit("restored"))
      .on(RoomEvent.AudioPlaybackStatusChanged, () => {
        if (!room.canPlaybackAudio) emit("blocked");
      });
    await room.connect(server_url, participant_token);
    if (this.current !== room) {
      void room.dispose();
      return;
    }
    if (room.name !== room_name) throw new Error("Room mismatch");
    await room.localParticipant.publishTrack(mic, {
      source: Track.Source.Microphone,
    });
    if (this.current !== room) return;
    try {
      await room.startAudio();
    } catch {
      emit("blocked");
    }
  }
  ready() {
    const room = this.current;
    return (
      !!room &&
      room.state === ConnectionState.Connected &&
      room.canPlaybackAudio &&
      this.mic?.mediaStreamTrack.readyState === "live" &&
      room.localParticipant.getTrackPublication(Track.Source.Microphone)
        ?.track === this.mic
    );
  }
  async mute(muted: boolean) {
    const mic = this.mic;
    if (!mic) throw new Error("Missing audio");
    if (muted) await mic.mute();
    else await mic.unmute();
    return mic.isMuted;
  }
  stop() {
    const room = this.current;
    this.current = undefined;
    this.mic?.stop();
    this.mic = undefined;
    if (!room) return;
    for (const participant of room.remoteParticipants.values()) {
      for (const publication of participant.audioTrackPublications.values()) {
        for (const element of publication.track?.detach() ?? [])
          element.pause();
      }
    }
    void room.dispose();
  }
  render(active: boolean) {
    return (
      this.current && (
        <RoomContext.Provider value={this.current}>
          <RoomAudioRenderer />
          {active && <AgentStatus />}
        </RoomContext.Provider>
      )
    );
  }
}
function AgentStatus() {
  const { state } = useVoiceAssistant();
  return (
    <span role="status">
      {state === "listening"
        ? "Слушаю"
        : state === "thinking"
          ? "Думаю…"
          : state === "speaking"
            ? "Говорю"
            : "На связи"}
    </span>
  );
}
