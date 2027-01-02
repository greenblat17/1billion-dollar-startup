import type { Snapshot, Intent } from "../integrations/core";
export type Reading = { lesson: Snapshot; received: number };
export type Call = Reading & {
  kind: "connecting" | "active" | "reconnecting";
  muted: boolean;
};
export type State =
  | { kind: "initializing" }
  | { kind: "error"; message: string; retry: boolean }
  | (Reading & { kind: "preparing"; message?: string })
  | Call
  | (Reading & {
      kind: "ending";
      outcome: "sending" | "accepted" | "unknown" | "waiting";
    })
  | (Reading & { kind: "ended" });

export function isCall(state: State): state is Call {
  return (
    state.kind === "connecting" ||
    state.kind === "active" ||
    state.kind === "reconnecting"
  );
}
export function intent({ availability }: Snapshot): Intent | undefined {
  if (availability.can_resume) return "resume";
  if (availability.can_join) return "join";
}
export function elapsed({ lesson, received }: Reading, now: number) {
  const timer = lesson.timer;
  if (!timer) return null;
  return (
    timer.elapsed_ms +
    (timer.running
      ? Math.max(
          0,
          Date.parse(lesson.server_time) -
            Date.parse(timer.as_of) +
            now -
            received,
        )
      : 0)
  );
}
export function remaining({ lesson, received }: Reading, now: number) {
  return Math.max(
    0,
    Date.parse(lesson.availability.opens_at) -
      Date.parse(lesson.server_time) -
      (now - received),
  );
}
export function reconcile(
  state: State,
  reading: Reading,
  mediaReady: boolean,
): State {
  const { lesson } = reading;
  if (state.kind === "ended") return state;
  if (lesson.status !== "scheduled" && lesson.status !== "in_progress")
    return { kind: "ended", ...reading };
  if (lesson.stop_intent)
    return { kind: "ending", outcome: "accepted", ...reading };
  if (state.kind === "ending") return { ...state, ...reading };
  if (!isCall(state)) return { kind: "preparing", ...reading };
  const session = lesson.voice_session;
  const active =
    mediaReady &&
    lesson.status === "in_progress" &&
    lesson.started_at &&
    session?.client_ready &&
    session.agent_ready;
  return {
    ...state,
    ...reading,
    kind: active
      ? "active"
      : state.kind === "connecting"
        ? "connecting"
        : "reconnecting",
  };
}
