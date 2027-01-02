import { createStore } from "zustand/vanilla";
import {
  HttpError,
  type Core,
  type Snapshot,
  type Connection,
  type Attempt,
  type Intent,
} from "../integrations/core";
import {
  intent,
  isCall,
  reconcile,
  remaining,
  type State,
  type Reading,
} from "./state";

export interface Voice {
  capture(): Promise<void>;
  connect(connection: Connection["connection"]): Promise<void>;
  ready(): boolean;
  mute(muted: boolean): Promise<boolean>;
  stop(): void;
}
export type Signal = "lost" | "restored" | "failed" | "blocked";
const unavailable = "Не удалось подключиться. Попробуйте ещё раз.";
const playback = "Не удалось включить звук. Откройте урок заново в Telegram.";
function micError(error: unknown) {
  if (error instanceof Error && error.name === "NotAllowedError")
    return "Разрешите Telegram доступ к микрофону в настройках устройства.";
  if (error instanceof Error && error.name === "NotFoundError")
    return "Микрофон не найден. Подключите микрофон и попробуйте ещё раз.";
  return "Микрофон недоступен. Проверьте настройки и попробуйте ещё раз.";
}
function failure(error: unknown): Extract<State, { kind: "error" }> {
  if (error instanceof HttpError) {
    if (error.status === 401)
      return {
        kind: "error",
        message: "Откройте урок заново из чата с Сашей.",
        retry: false,
      };
    if (error.status === 403 || error.status === 404)
      return { kind: "error", message: "Этот урок недоступен", retry: false };
  }
  return { kind: "error", message: "Не удалось загрузить урок", retry: true };
}

export class Coordinator {
  readonly store = createStore<State>(() => ({ kind: "initializing" }));
  private operation = new AbortController();
  private last?: Reading;
  private attempt?: Attempt;
  private polling?: number;
  private busy = false;
  private background = false;
  private endKey?: string;
  private endingAt?: number;
  private pendingJoin?: { intent: Intent; key: string };
  private mutedPending = false;
  private readyEpoch?: number;
  private readyKey?: { epoch: number; key: string };
  constructor(
    private core: Core,
    private voice: Voice,
  ) {}
  private set(state: State) {
    this.store.setState(state, true);
  }
  private reset() {
    this.operation.abort();
    this.operation = new AbortController();
    clearTimeout(this.polling);
    this.busy = false;
    return this.operation.signal;
  }
  private stop() {
    this.voice.stop();
    this.attempt = undefined;
    this.readyEpoch = undefined;
    this.mutedPending = false;
    this.readyKey = undefined;
  }
  private schedule() {
    clearTimeout(this.polling);
    const state = this.store.getState();
    if (
      this.background ||
      state.kind === "ended" ||
      state.kind === "error" ||
      state.kind === "initializing"
    )
      return;
    let delay = 15000;
    if (state.kind === "ending") {
      this.endingAt ??= performance.now() + 15000;
      if (performance.now() >= this.endingAt) {
        if (state.outcome === "accepted")
          this.set({ ...state, outcome: "waiting" });
        return;
      }
      delay = 1000;
    } else if (state.kind === "connecting") delay = 1000;
    else if (state.kind === "reconnecting") delay = 3000;
    else if (state.kind === "preparing" && !intent(state.lesson)) {
      const untilOpen = remaining(state, performance.now());
      if (untilOpen > 0) delay = Math.min(delay, untilOpen);
    }
    this.polling = window.setTimeout(
      () => void this.refresh(),
      Math.ceil(delay),
    );
  }
  private accept(lesson: Snapshot) {
    const previous = this.last?.lesson;
    if (
      previous &&
      (lesson.revision < previous.revision ||
        (lesson.revision === previous.revision &&
          Date.parse(lesson.server_time) < Date.parse(previous.server_time)))
    ) {
      if (this.store.getState().kind === "initializing")
        this.set(failure(null));
      return false;
    }
    if (
      previous?.timer &&
      lesson.timer &&
      Date.parse(lesson.timer.as_of) < Date.parse(previous.timer.as_of)
    )
      lesson = { ...lesson, timer: previous.timer };
    this.last = { lesson, received: performance.now() };
    const state = reconcile(
      this.store.getState(),
      this.last,
      this.voice.ready() &&
        this.attempt?.voice_session_id ===
          lesson.voice_session?.voice_session_id &&
        this.readyEpoch === lesson.voice_session?.connection_epoch,
    );
    if (state.kind === "ending" || state.kind === "ended") this.stop();
    this.set(state);
    return isCall(state);
  }
  async refresh(message?: string) {
    if (this.busy || this.background || this.store.getState().kind === "ended")
      return;
    this.busy = true;
    const signal = this.operation.signal;
    try {
      const lesson = await this.core.get(signal);
      if (signal.aborted) return;
      if (this.accept(lesson)) {
        const session = lesson.voice_session;
        if (
          !session ||
          session.voice_session_id !== this.attempt?.voice_session_id
        ) {
          this.stop();
          this.set({
            kind: "preparing",
            lesson,
            received: performance.now(),
            message: unavailable,
          });
        } else if (
          this.voice.ready() &&
          this.readyEpoch !== session.connection_epoch
        ) {
          this.attempt = {
            voice_session_id: session.voice_session_id,
            connection_epoch: session.connection_epoch,
          };
          await this.reportReady(signal);
        }
      }
      const state = this.store.getState();
      if (!signal.aborted && message && state.kind === "preparing")
        this.set({ ...state, message });
    } catch (error) {
      if (signal.aborted) return;
      const state = this.store.getState();
      const problem = failure(error);
      if (state.kind !== "ending" && (!isCall(state) || !problem.retry)) {
        this.stop();
        this.set(problem);
      }
    } finally {
      if (!signal.aborted) {
        this.busy = false;
        this.schedule();
      }
    }
  }
  async start() {
    const state = this.store.getState();
    if (state.kind !== "preparing" || this.background) return;
    const action = intent(state.lesson);
    if (!action) return;
    const signal = this.reset();
    this.set({ ...state, kind: "connecting", muted: false });
    let captured = false;
    try {
      await this.voice.capture();
      if (signal.aborted) return;
      captured = true;
      if (this.pendingJoin?.intent !== action)
        this.pendingJoin = { intent: action, key: crypto.randomUUID() };
      const result = await this.core.join(action, this.pendingJoin.key, signal);
      if (signal.aborted) return;
      this.pendingJoin = undefined;
      if (!this.accept(result.lesson)) {
        if (isCall(this.store.getState())) throw new Error("Old Join");
        return;
      }
      this.attempt = {
        voice_session_id: result.voice_session_id,
        connection_epoch: result.connection_epoch,
      };
      await this.voice.connect(result.connection);
      if (signal.aborted) return;
      await this.reportReady(signal);
    } catch (error) {
      if (signal.aborted) return;
      if (
        error instanceof HttpError &&
        error.status < 500 &&
        error.status !== 429
      )
        this.pendingJoin = undefined;
      if (!captured) {
        this.stop();
        this.set({ ...state, message: micError(error) });
      } else await this.recover(unavailable);
    } finally {
      if (!signal.aborted) this.schedule();
    }
  }
  private async reportReady(signal: AbortSignal) {
    if (!this.attempt || !this.voice.ready())
      throw new Error("Audio unavailable");
    const epoch = this.attempt.connection_epoch;
    if (this.readyKey?.epoch !== epoch)
      this.readyKey = { epoch, key: crypto.randomUUID() };
    const lesson = await this.core.ready(
      this.attempt,
      true,
      signal,
      this.readyKey.key,
    );
    if (signal.aborted) return;
    this.readyKey = undefined;
    this.readyEpoch = epoch;
    this.accept(lesson);
  }
  private async recover(message: string) {
    const attempt = this.attempt;
    this.reset();
    this.stop();
    this.set({ kind: "initializing" });
    if (attempt)
      void this.core
        .ready(attempt, false, this.operation.signal)
        .catch(() => {});
    await this.refresh(message);
  }
  media(event: Signal) {
    const state = this.store.getState();
    if (!isCall(state)) return;
    if (event === "failed" || event === "blocked") {
      void this.recover(event === "blocked" ? playback : unavailable);
      return;
    }
    this.reset();
    this.readyEpoch = undefined;
    this.set({ ...state, kind: "reconnecting" });
    if (event === "restored") void this.refresh();
    else this.schedule();
  }
  async mute() {
    const state = this.store.getState();
    if (state.kind !== "active" || this.mutedPending) return;
    this.mutedPending = true;
    const attempt = this.attempt;
    try {
      const muted = await this.voice.mute(!state.muted);
      const current = this.store.getState();
      if (isCall(current) && attempt === this.attempt)
        this.set({ ...current, muted });
    } catch {
      if (attempt === this.attempt) this.media("failed");
    } finally {
      this.mutedPending = false;
    }
  }
  async end() {
    const state = this.store.getState();
    if (
      !isCall(state) &&
      !(state.kind === "ending" && state.outcome === "unknown")
    )
      return;
    const signal = this.reset();
    this.stop();
    this.endKey ??= crypto.randomUUID();
    this.endingAt = performance.now() + 15000;
    this.set({ ...state, kind: "ending", outcome: "sending" });
    try {
      if (state.kind === "ending") {
        const latest = await this.core.get(signal);
        if (signal.aborted) return;
        this.accept(latest);
        if (latest.stop_intent || this.store.getState().kind === "ended")
          return;
      }
      const result = await this.core.end(this.endKey, signal);
      if (signal.aborted) return;
      this.accept(result);
      const current = this.store.getState();
      if (current.kind === "ending" && current.outcome === "sending")
        throw new Error("Unconfirmed End");
    } catch {
      if (signal.aborted) return;
      this.set({ ...state, kind: "ending", outcome: "unknown" });
      await this.refresh();
    } finally {
      if (!signal.aborted) this.schedule();
    }
  }
  visibility(hidden: boolean) {
    if (hidden === this.background) return;
    this.background = hidden;
    const state = this.store.getState();
    if (!hidden) {
      void this.refresh();
      return;
    }
    if (state.kind === "ending") {
      clearTimeout(this.polling);
      return;
    }
    this.reset();
    const attempt = this.attempt;
    this.stop();
    if (isCall(state) || state.kind === "preparing")
      this.set({ kind: "initializing" });
    if (attempt)
      void this.core
        .ready(attempt, false, new AbortController().signal)
        .catch(() => {});
  }
}
