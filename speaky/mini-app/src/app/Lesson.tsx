import { Dialog } from "@base-ui/react/dialog";
import {
  CircleCheck,
  CirclePause,
  Mic,
  MicOff,
  Phone,
  PhoneOff,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useStore } from "zustand";
import type { Coordinator } from "../lesson/coordinator";
import {
  isCall,
  elapsed,
  remaining,
  intent,
  type Reading,
} from "../lesson/state";
import type { Snapshot } from "../integrations/core";

function duration(ms: number) {
  const seconds = Math.floor(ms / 1000);
  return [Math.floor(seconds / 60), seconds % 60]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
}
function Timer({
  reading,
  running,
  countdown = false,
}: {
  reading: Reading;
  running: boolean;
  countdown?: boolean;
}) {
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    if (!running) return;
    const interval = window.setInterval(() => setNow(performance.now()), 1000);
    return () => clearInterval(interval);
  }, [running]);
  const current = Math.max(now, reading.received);
  const time = countdown
    ? Math.ceil(remaining(reading, current) / 1000) * 1000
    : elapsed(reading, current);
  return <time>{time === null ? "—:—" : duration(time)}</time>;
}
function Portrait() {
  return (
    <>
      <img src="/sasha.jpg" alt="" />
      <h1>Саша</h1>
    </>
  );
}
function label(lesson: Snapshot) {
  return (
    (lesson.type === "trial" ? "Пробный урок" : "Урок английского") +
    " · " +
    lesson.duration_minutes +
    " мин"
  );
}
function unavailable(lesson: Snapshot) {
  if (lesson.status === "cancelled") return "Урок отменён";
  if (lesson.status === "no_show") return "Время подключения истекло";
  switch (lesson.availability.reason) {
    case "JOIN_WINDOW_EXPIRED":
      return "Время подключения истекло";
    case "SESSION_ALREADY_ACTIVE":
      return "Урок уже открыт. Дождитесь возможности продолжить.";
    case "RESUME_UNAVAILABLE":
      return "Продолжить урок сейчас нельзя";
    case "SUBSCRIPTION_REQUIRED":
      return "Для этого урока нужна подписка";
    case "TRIAL_USED":
      return "Пробный урок уже использован";
    default:
      return "Этот урок сейчас недоступен";
  }
}
function End({ confirm }: { confirm: () => void }) {
  return (
    <Dialog.Root>
      <Dialog.Trigger className="round danger" aria-label="Завершить урок">
        <PhoneOff />
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Backdrop className="backdrop" />
        <Dialog.Popup className="popup">
          <Dialog.Title>Завершить урок?</Dialog.Title>
          <Dialog.Description>
            Вернуться к этому звонку уже не получится.
          </Dialog.Description>
          <Dialog.Close className="primary">Продолжить разговор</Dialog.Close>
          <button className="danger primary" onClick={confirm}>
            Завершить
          </button>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
export function Notice({
  message,
  children,
}: {
  message: string;
  children?: ReactNode;
}) {
  return (
    <main>
      <section>
        <h1 role="status">{message}</h1>
      </section>
      <footer>{children}</footer>
    </main>
  );
}
export function Lesson({
  coordinator,
  close,
  audio,
}: {
  coordinator: Coordinator;
  close: () => void;
  audio: (active: boolean) => ReactNode;
}) {
  const state = useStore(coordinator.store);
  const back = (
    <button className="secondary" onClick={close}>
      Вернуться в чат
    </button>
  );
  if (state.kind === "initializing")
    return <Notice message="Открываем урок…" />;
  if (state.kind === "error")
    return (
      <Notice message={state.message}>
        {state.retry && (
          <button
            className="primary"
            onClick={() => void coordinator.refresh()}
          >
            Повторить
          </button>
        )}
        {back}
      </Notice>
    );
  if (state.kind === "ending")
    return (
      <Notice
        message={
          state.outcome === "unknown"
            ? "Звук выключен. Не удалось подтвердить завершение."
            : state.outcome === "waiting"
              ? "Звонок остановлен. Уточняем итог."
              : "Завершаем урок…"
        }
      >
        {state.outcome === "unknown" && (
          <button className="primary" onClick={() => void coordinator.end()}>
            Повторить завершение
          </button>
        )}
        {back}
      </Notice>
    );
  const { lesson } = state;
  if (isCall(state)) {
    const active = state.kind === "active";
    return (
      <main className={"call " + state.kind}>
        <header>
          {label(lesson)}
          <Timer reading={state} running={active} />
        </header>
        <section>
          <Portrait />
          {!active && (
            <span role="status">
              {state.kind === "connecting"
                ? "Подключаемся…"
                : "Восстанавливаем связь…"}
            </span>
          )}
          {audio(active)}
        </section>
        <footer className="flex justify-center gap-8">
          <button
            className="round"
            aria-label={
              state.muted ? "Включить микрофон" : "Выключить микрофон"
            }
            disabled={!active}
            onClick={() => void coordinator.mute()}
          >
            {state.muted ? <MicOff /> : <Mic />}
          </button>
          <End confirm={() => void coordinator.end()} />
        </footer>
      </main>
    );
  }
  if (
    state.kind === "ended" &&
    lesson.status !== "cancelled" &&
    lesson.status !== "no_show"
  ) {
    const finished = lesson.status === "completed";
    return (
      <main>
        <section>
          {finished ? <CircleCheck size={84} /> : <CirclePause size={84} />}
          <h1>
            {finished
              ? "Урок завершён"
              : lesson.status === "ended_early"
                ? "Урок завершён досрочно"
                : "Связь прервалась"}
          </h1>
          {lesson.completion && (
            <time>{duration(lesson.completion.duration_seconds * 1000)}</time>
          )}
          <p>
            {finished
              ? lesson.type === "trial"
                ? "Напишу в Telegram, когда план занятий будет готов."
                : "Результаты появятся после обработки."
              : "Вернитесь в чат с Сашей."}
          </p>
        </section>
        <footer>{back}</footer>
      </main>
    );
  }
  const action = state.kind === "preparing" ? intent(lesson) : undefined;
  const early =
    state.kind === "preparing" &&
    !action &&
    (lesson.availability.reason === "JOIN_TOO_EARLY" ||
      !lesson.availability.reason) &&
    remaining(state, state.received) > 0;
  return (
    <main>
      <section>
        <Portrait />
        <p>ИИ-репетитор</p>
        <h2>{label(lesson)}</h2>
        <p role="status">
          {early ? (
            <>
              До подключения <Timer reading={state} running countdown />
            </>
          ) : action ? (
            action === "join" ? (
              "Можно подключиться"
            ) : (
              "Можно продолжить урок"
            )
          ) : (
            unavailable(lesson)
          )}
        </p>
        {state.kind === "preparing" && state.message && (
          <p role="alert">{state.message}</p>
        )}
      </section>
      <footer>
        {(action || early) && (
          <button
            className="primary"
            disabled={!action}
            onClick={() => void coordinator.start()}
          >
            <Phone size={20} />
            {action === "resume" ? "Продолжить урок" : "Начать урок"}
          </button>
        )}
        {action ? <small>Микрофон включится после нажатия</small> : back}
      </footer>
    </main>
  );
}
