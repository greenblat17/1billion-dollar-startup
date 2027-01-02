import { createRoot } from "react-dom/client";
import { Lesson, Notice } from "./app/Lesson";
import { Coordinator } from "./lesson/coordinator";
import { isCall } from "./lesson/state";
import { coreApi } from "./integrations/core";
import { LiveVoice } from "./integrations/livekit";
import { lessonId, telegram } from "./integrations/telegram";
import "@fontsource-variable/inter/index.css";
import "./style.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing root");
let coordinator: Coordinator;
const app = createRoot(root, {
  onUncaughtError: () => {
    coordinator?.visibility(true);
    root.textContent = "Откройте урок заново из чата с Сашей.";
  },
});
function launch() {
  const shell = telegram();
  const id = lessonId();
  if (!id || !shell.initData) {
    app.render(
      <Notice
        message={
          id
            ? "Откройте урок заново из чата с Сашей."
            : "Не удалось открыть урок"
        }
      >
        <button onClick={shell.close}>Вернуться в чат</button>
      </Notice>,
    );
    return;
  }
  const voice = new LiveVoice((event) => coordinator.media(event));
  coordinator = new Coordinator(coreApi(id, shell.initData), voice);
  coordinator.store.subscribe((next, previous) => {
    if (isCall(next) !== isCall(previous)) shell.call(isCall(next));
  });
  shell.observe((hidden) => coordinator.visibility(hidden));
  app.render(
    <Lesson
      coordinator={coordinator}
      audio={(active) => voice.render(active)}
      close={shell.close}
    />,
  );
  void coordinator.refresh();
}
try {
  launch();
} catch {
  app.render(<Notice message="Откройте урок из чата с Сашей в Telegram." />);
}
