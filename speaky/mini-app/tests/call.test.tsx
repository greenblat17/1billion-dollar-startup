import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { coreApi } from "../src/integrations/core";
import { Coordinator } from "../src/lesson/coordinator";
import { Lesson } from "../src/app/Lesson";
import { mockCore } from "./core";

afterEach(cleanup);

function setup(...names: string[]) {
  const requests = mockCore(...names);
  let mic = false;
  let audio = false;
  const voice = {
    capture: vi.fn(async () => {
      mic = true;
    }),
    connect: vi.fn(async () => {
      audio = true;
    }),
    ready: () => audio,
    mute: async (value: boolean) => {
      mic = !value;
      return value;
    },
    stop: () => {
      mic = false;
      audio = false;
    },
  };
  const call = new Coordinator(coreApi("l1", "signed+raw%20"), voice);
  render(<Lesson coordinator={call} close={() => {}} audio={() => null} />);
  return { call, voice, requests, playing: () => audio, sending: () => mic };
}
it("keeps the original lesson, waits for both parties and stops audio immediately only after confirmation", async () => {
  const app = setup(
    "snapshot",
    "join",
    "client-ready",
    "active",
    "end",
    "terminal",
  );
  const { requests, call } = app;
  await call.refresh();
  expect(app.sending()).toBe(false);
  expect(requests.map((r) => r.method)).toEqual(["GET"]);
  fireEvent.click(await screen.findByText("Начать урок"));
  await waitFor(() => expect(requests).toHaveLength(3));
  expect(screen.getByText("Подключаемся…")).toBeTruthy();
  expect(await requests[1]?.json()).toEqual({ intent: "join" });
  expect(await requests[2]?.json()).toEqual({
    voice_session_id: "v1",
    connection_epoch: 1,
    ready: true,
  });
  await call.refresh();
  fireEvent.click(await screen.findByLabelText("Выключить микрофон"));
  await screen.findByLabelText("Включить микрофон");
  expect(app.playing()).toBe(true);
  expect(app.sending()).toBe(false);
  fireEvent.click(screen.getByLabelText("Включить микрофон"));
  await screen.findByLabelText("Выключить микрофон");
  fireEvent.click(screen.getByLabelText("Завершить урок"));
  fireEvent.click(await screen.findByText("Продолжить разговор"));
  expect(app.playing() && app.sending()).toBe(true);
  expect(requests).toHaveLength(4);
  fireEvent.click(screen.getByLabelText("Завершить урок"));
  fireEvent.click(await screen.findByText("Завершить"));
  expect(app.playing() || app.sending()).toBe(false);
  await waitFor(() =>
    expect(call.store.getState()).toMatchObject({
      kind: "ending",
      outcome: "accepted",
    }),
  );
  await call.refresh();
  expect(call.store.getState().kind).toBe("ended");
  expect(requests).toHaveLength(6);
  for (const request of requests) {
    expect(request.headers.get("X-Telegram-Init-Data")).toBe("signed+raw%20");
    expect(request.url).toMatch(/\/v1\/lessons\/l1(\/|$)/);
    if (request.method === "POST")
      expect(request.headers.get("Idempotency-Key")).toBeTruthy();
  }
});
it("denied mic sends no mutation", async () => {
  const { voice, call, requests } = setup("snapshot");
  voice.capture.mockRejectedValueOnce(new DOMException("", "NotAllowedError"));
  await call.refresh();
  await call.start();
  expect(requests).toHaveLength(1);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(call.store.getState()).toMatchObject({
    kind: "preparing",
    lesson: { started_at: null },
  });
  call.visibility(true);
});
it("stops in background, sends only one loss and requires the allowed manual resume", async () => {
  const { call, requests, playing, sending } = setup(
    "snapshot",
    "join",
    "client-ready",
    "active",
    "loss",
    "recovering",
    "resume",
    "client-restored",
  );
  await call.refresh();
  await call.start();
  await call.refresh();
  call.visibility(true);
  call.visibility(true);
  expect(playing() || sending()).toBe(false);
  call.visibility(false);
  await screen.findByText("Продолжить урок");
  expect(await requests[4]?.json()).toEqual({
    voice_session_id: "v1",
    connection_epoch: 1,
    ready: false,
  });
  expect(requests).toHaveLength(6);
  expect(sending()).toBe(false);
  await call.start();
  expect(await requests[6]?.json()).toEqual({ intent: "resume" });
  expect(await requests[7]?.json()).toMatchObject({
    connection_epoch: 3,
    ready: true,
  });
  expect(requests.some((r) => r.url.endsWith("/end"))).toBe(false);
  call.visibility(true);
});
it("reconciles SDK recovery, preserves mute and never issues a second Join", async () => {
  const { call, requests, sending } = setup(
    "snapshot",
    "join",
    "client-ready",
    "active",
    "recovering",
    "reconnected",
  );
  await call.refresh();
  await call.start();
  await call.refresh();
  await call.mute();
  call.media("lost");
  expect(call.store.getState().kind).toBe("reconnecting");
  call.media("restored");
  await waitFor(() =>
    expect(call.store.getState()).toMatchObject({
      kind: "active",
      muted: true,
    }),
  );
  expect(sending()).toBe(false);
  expect(requests.filter((r) => r.url.endsWith("/join"))).toHaveLength(1);
  expect(await requests.at(-1)?.json()).toEqual({
    voice_session_id: "v1",
    connection_epoch: 2,
    ready: true,
  });
  call.visibility(true);
});
it("ignores an old snapshot and honors stop intent after reload", async () => {
  const { call, requests } = setup("active", "snapshot", "reload", "terminal");
  await call.refresh();
  await call.refresh();
  expect(call.store.getState()).toMatchObject({ lesson: { revision: 5 } });
  await call.refresh();
  await call.start();
  await call.end();
  expect(call.store.getState()).toMatchObject({
    kind: "ending",
    outcome: "accepted",
  });
  await call.refresh();
  expect(requests.every((r) => r.method === "GET")).toBe(true);
});
it("End wins over pending microphone permission and duplicate Join", async () => {
  const { call, voice, requests } = setup("snapshot", "cancel-before-start");
  const capture = Promise.withResolvers<void>();
  voice.capture.mockReturnValue(capture.promise);
  await call.refresh();
  const first = call.start();
  await call.start();
  await call.end();
  capture.resolve();
  await first;
  expect(voice.capture).toHaveBeenCalledTimes(1);
  expect(requests.map((r) => new URL(r.url).pathname)).toEqual([
    "/v1/lessons/l1",
    "/v1/lessons/l1/end",
  ]);
  call.visibility(true);
});
it("checks Core before repeating a lost End with its original key and keeps audio off", async () => {
  const { call, requests, playing, sending } = setup(
    "snapshot",
    "join",
    "client-ready",
    "active",
    "lost-response",
    "active",
    "active",
    "end",
    "terminal",
  );
  await call.refresh();
  await call.start();
  await call.refresh();
  await call.end();
  expect(call.store.getState()).toMatchObject({
    kind: "ending",
    outcome: "unknown",
  });
  await call.start();
  expect(playing() || sending()).toBe(false);
  await call.end();
  expect(requests.slice(4).map((r) => r.method)).toEqual([
    "POST",
    "GET",
    "GET",
    "POST",
  ]);
  expect(requests[4]?.headers.get("Idempotency-Key")).toBe(
    requests[7]?.headers.get("Idempotency-Key"),
  );
  await call.refresh();
  expect(call.store.getState().kind).toBe("ended");
});
it("releases capture after publication failure without claiming readiness", async () => {
  const { call, voice, requests, sending } = setup(
    "snapshot",
    "join",
    "loss",
    "recovering",
  );
  voice.connect.mockRejectedValueOnce(new Error("autoplay"));
  await call.refresh();
  await call.start();
  expect(sending()).toBe(false);
  expect(await requests[2]?.json()).toMatchObject({ ready: false });
  expect(call.store.getState()).toMatchObject({ kind: "preparing" });
  call.visibility(true);
});
it("restores the original Join operation only after reconciliation", async () => {
  const { call, requests } = setup(
    "snapshot",
    "lost-response",
    "snapshot",
    "join-replay",
    "client-ready",
  );
  await call.refresh();
  await call.start();
  await call.start();
  expect(requests.map((r) => r.method)).toEqual([
    "GET",
    "POST",
    "GET",
    "POST",
    "POST",
  ]);
  expect(requests[1]?.headers.get("Idempotency-Key")).toBe(
    requests[3]?.headers.get("Idempotency-Key"),
  );
  call.visibility(true);
});
