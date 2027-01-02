import createClient from "openapi-fetch";
import { z } from "zod";
import type { components, paths } from "./core.gen";

type Schema = components["schemas"];
const id = z.string().min(1);
const utc = z.iso.datetime();
const positive = z.int().positive();
const snapshot = z.object({
  lesson_id: id,
  type: z.enum(["trial", "regular"]),
  status: z.enum([
    "scheduled",
    "in_progress",
    "completed",
    "cancelled",
    "no_show",
    "interrupted",
    "ended_early",
  ]),
  scheduled_at: utc,
  duration_minutes: positive,
  started_at: utc.nullable(),
  revision: positive,
  server_time: utc,
  availability: z.object({
    can_join: z.boolean(),
    can_resume: z.boolean(),
    reason: id.nullable(),
    opens_at: utc,
    closes_at: utc,
  }),
  voice_session: z
    .object({
      voice_session_id: id,
      connection_epoch: positive,
      client_ready: z.boolean(),
      agent_ready: z.boolean(),
      recovery_deadline: utc.nullable(),
    })
    .nullable(),
  timer: z
    .object({
      elapsed_ms: z.int().nonnegative(),
      running: z.boolean(),
      as_of: utc,
    })
    .nullable(),
  stop_intent: z.object({ id, accepted_at: utc }).nullable(),
  completion: z
    .object({ ended_at: utc, duration_seconds: z.int().nonnegative() })
    .nullable(),
}) satisfies z.ZodType<Schema["Snapshot"]>;
const connection = z.object({
  voice_session_id: id,
  connection_epoch: positive,
  connection: z.object({
    room_name: id,
    server_url: z.url({ protocol: /^wss$/ }),
    participant_token: id,
  }),
  lesson: snapshot,
}) satisfies z.ZodType<Schema["Connection"]>;

export type Snapshot = Schema["Snapshot"];
export type Connection = Schema["Connection"];
export type Intent = Schema["Join"]["intent"];
export type Attempt = Omit<Schema["ClientReady"], "ready">;
export class HttpError extends Error {
  constructor(readonly status: number) {
    super("Core");
  }
}
export function coreApi(lessonId: string, initData: string) {
  const client = createClient<paths>({
    baseUrl: location.origin,
    headers: { "X-Telegram-Init-Data": initData },
    cache: "no-store",
    redirect: "error",
    credentials: "omit",
  });
  const path = { lesson_id: lessonId };
  const command = (key: string) => ({
    path,
    header: { "Idempotency-Key": key },
  });
  const timeout = (signal: AbortSignal) =>
    AbortSignal.any([signal, AbortSignal.timeout(5000)]);
  function read(result: { response: Response; data?: unknown }) {
    if (!result.response.ok) throw new HttpError(result.response.status);
    return result.data;
  }
  function owned(raw: unknown) {
    const lesson = snapshot.parse(raw);
    if (lesson.lesson_id !== lessonId) throw new Error("Lesson mismatch");
    return lesson;
  }
  return {
    async get(signal: AbortSignal) {
      return owned(
        read(
          await client.GET("/v1/lessons/{lesson_id}", {
            params: { path },
            signal: timeout(signal),
          }),
        ),
      );
    },
    async join(intent: Intent, key: string, signal: AbortSignal) {
      const result = connection.parse(
        read(
          await client.POST("/v1/lessons/{lesson_id}/join", {
            params: command(key),
            body: { intent },
            signal: timeout(signal),
          }),
        ),
      );
      const session = result.lesson.voice_session;
      if (
        result.lesson.lesson_id !== lessonId ||
        session?.voice_session_id !== result.voice_session_id ||
        session.connection_epoch !== result.connection_epoch ||
        result.connection.room_name !== "speaky_" + result.voice_session_id
      )
        throw new Error("Join mismatch");
      return result;
    },
    async ready(
      attempt: Attempt,
      ready: boolean,
      signal: AbortSignal,
      key: string = crypto.randomUUID(),
    ) {
      return owned(
        read(
          await client.POST("/v1/lessons/{lesson_id}/ready", {
            params: command(key),
            body: { ...attempt, ready },
            signal: timeout(signal),
            keepalive: !ready,
          }),
        ),
      );
    },
    async end(key: string, signal: AbortSignal) {
      const result = await client.POST("/v1/lessons/{lesson_id}/end", {
        params: command(key),
        body: {},
        signal: timeout(signal),
        keepalive: true,
      });
      const raw = read(result);
      if (result.response.status === 202) {
        const accepted = z
          .object({ lesson: snapshot, stop_intent_id: id })
          .parse(raw);
        if (accepted.lesson.stop_intent?.id !== accepted.stop_intent_id)
          throw new Error("Intent mismatch");
        return owned(accepted.lesson);
      }
      return owned(raw);
    },
  };
}
export type Core = ReturnType<typeof coreApi>;
