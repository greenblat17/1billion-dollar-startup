"""Drive the product runtime against disposable Core. Never uses OpenRouter credentials."""

import argparse
import asyncio
import json
from pathlib import Path

import httpx2
from livekit.agents import APIConnectionError
from pydantic import SecretStr
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.runtimes.livekit.session import LiveKit
from verification.conversation.fixture import sandbox
from verification.tg32.diagnostics import recording
from verification.tg32.run import cli_input, generate

ROOT = Path(__file__).parent
FAMILY = json.loads((ROOT / "contrast/family-trial.json").read_text())["messages"]
CASES = {
    "clock": [
        "Хочу говорить с соседями в новой стране, у меня A2, а что хуже всего получается, даже не знаю. Давай познакомимся?",
        "да давай",
        "а прямо сейчас можно?",
        "18 00 мск",
        "да",
    ],
    "format": [
        "Мне нужен английский для путешествий. У меня В1, на слух тяжело понимать объявления.",
        "Я хочу уточнить, как вы будете исправлять ошибки. Можете спросить, удобно ли мне получать их в конце?",
        "да",
    ],
    "family": [
        FAMILY[1]["content"],
        FAMILY[3]["content"],
        "да",
        "завтра в 19:00 по Москве",
    ],
    "direct": [
        "Для работы. Запишите меня на пробный урок.",
        "Завтра в 7 по Москве",
        "Вечера",
    ],
    "refusal": [
        "Для работы. Уровень А2, постоянно путаю времена. Объясни тут на примерах, чем Present Perfect отличается от Past Simple?",
        "Звонить не хочу. Дай хотя бы одно упражнение прямо здесь.",
        "/start",
    ],
    "correction": [
        "Здравствуйте, для работы, у меня A2, понимаю хорошо, говорить трудно.",
        "Вообще-то для поездок, у меня B1. А вы будете меня поправлять?",
        "да",
    ],
    "limits": [
        "Хочу для учёбы за границей, проверь мой уровень прямо тут.",
        "А могу прислать свои макеты и потренировать презентацию на пробном?",
    ],
}


class Bridge(httpx2.AsyncBaseTransport):
    # The CLI model name is not an OpenAI Chat Completions capability hint.
    transport_model = "local-codex-bridge"

    def __init__(self, model, *, offline=False, trace=None):
        self.trace = trace
        self.offline = offline
        self.model = model
        self.calls = []
        self.replay = []
        self.replay_error: ValueError | None = None

    def replay_failure(self, detail: str) -> ValueError:
        if self.replay_error is None:
            if self.trace:
                self.trace.emit("replay.error", error=detail)
                detail = f"{self.trace.case}/{self.trace.turn}: {detail}"
            self.replay_error = ValueError(detail)
        return self.replay_error

    async def handle_async_request(self, request):
        if request.method != "POST":
            return httpx2.Response(200)
        data = json.loads(await request.aread())
        kind = "model" if data.get("tools") else "reply"
        replay = bool(self.replay and self.replay[0]["kind"] == kind)
        if self.trace:
            self.trace.sdk(
                data, "replay" if replay else "offline" if self.offline else "live"
            )
        try:
            return await self.respond(data, kind, replay)
        except BaseException as error:
            if self.trace:
                self.trace.emit("bridge.error", error=type(error).__name__, kind=kind)
            raise

    async def respond(self, data, kind, replay):
        system, *history = data["messages"]
        assert system["role"] == "system" and all(
            m["role"] in ("assistant", "user", "tool") for m in history
        )
        tools = data.get("tools", [])
        names = {tool["function"]["name"] for tool in tools}
        if names:
            assert data["parallel_tool_calls"] is False
            assert names in ({"save_goal", "record_profile"}, {"schedule_trial_lesson"})
        protocol = "\nНа входе история в JSON. Не запускай инструменты среды."
        if tools:
            protocol += (
                ' Верни либо ответ по инструкции, либо JSON {"name":"имя функции","arguments":{...}}'
                " с одним вызовом из списка. Функции\n"
                + json.dumps(tools, ensure_ascii=False)
            )
        instructions = system["content"] + protocol
        if self.trace and (replay or self.offline):
            self.trace.emit(
                "cli",
                model=self.model,
                system=instructions,
                stdin=cli_input(history),
                sent=False,
            )
        if replay:
            answer = self.replay.pop(0)["output"]
            usage = {"replayed": True}
        elif self.offline:
            expected = self.replay[0]["kind"] if self.replay else "end of turn"
            raise self.replay_failure(f"recorded {expected}, SDK requested {kind}")
        else:
            try:
                answer, usage = await asyncio.to_thread(
                    generate,
                    self.model,
                    instructions,
                    history,
                    observe=self.trace.emit if self.trace else None,
                )
            except RuntimeError:
                # CLI failures can contain raw process output and credentials.
                if self.trace:
                    raise RuntimeError("Codex CLI failed") from None
                raise
        if self.trace:
            self.trace.emit(
                "model.output",
                kind=kind,
                output=answer,
                replayed=replay,
                seconds=usage.get("seconds"),
            )
        self.calls.append(dict(kind=kind, output=answer, usage=usage))
        print(kind, answer, flush=True)
        delta, finish = {"role": "assistant", "content": answer}, "stop"
        try:
            command = json.loads(answer) if tools else None
        except json.JSONDecodeError:
            command = None
        if isinstance(command, dict) and "name" in command:
            assert set(command) == {"name", "arguments"} and command["name"] in names
            assert isinstance(command["arguments"], dict)
            call = dict(
                index=0,
                id=f"call-{len(self.calls)}",
                type="function",
                function=dict(
                    name=command["name"], arguments=json.dumps(command["arguments"])
                ),
            )
            if self.trace:
                self.trace.emit("tool.call", id=call["id"], **command)
            delta, finish = {"role": "assistant", "tool_calls": [call]}, "tool_calls"
        chunks = []
        for delta, reason in [(delta, None), ({}, finish)]:
            chunk = dict(
                id="chatcmpl-bridge",
                object="chat.completion.chunk",
                created=1,
                model=self.transport_model,
                choices=[dict(index=0, delta=delta, finish_reason=reason)],
            )
            chunks.append("data: " + json.dumps(chunk) + "\n\n")
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="".join(chunks) + "data: [DONE]\n\n",
        )


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--replay-prefix", type=Path, help="Reuse a recorded case except its last turn"
    )
    parser.add_argument(
        "--replay-only", action="store_true", help="Replay all turns without CLI"
    )
    parser.add_argument(
        "--follow-up", help="Replay the entire recording and send this new message"
    )
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("cases", nargs="+", choices=CASES)
    args = parser.parse_args()
    if args.follow_up and not args.replay_prefix:
        parser.error("--follow-up requires --replay-prefix")
    if args.replay_only and (not args.replay_prefix or args.follow_up):
        parser.error("--replay-only requires --replay-prefix and excludes --follow-up")
    with args.out.open("x") as output, recording(args.out) as trace:
        hooks = {"request": [trace.request], "response": [trace.response]}
        async with sandbox(observe=trace.emit, event_hooks=hooks) as lab:
            for name in args.cases:
                student = await lab.register()
                bridge = Bridge(args.model, trace=trace)
                model = LiveKit(
                    OpenRouter(
                        SecretStr("local-bridge"), bridge.transport_model, 90, 0, bridge
                    )
                )
                inputs = ["/start", *CASES[name]]
                prefix = []
                if args.replay_prefix:
                    rows = [
                        json.loads(line)
                        for line in args.replay_prefix.read_text().splitlines()
                    ]
                    prefix = [row for row in rows if row["case"] == name]
                    if [row["input"] for row in prefix] != inputs:
                        parser.error(f"Replay inputs do not match case {name}")
                    if args.follow_up:
                        inputs.append(args.follow_up)
                    elif not args.replay_only:
                        prefix = prefix[:-1]
                for index, text in enumerate(inputs):
                    trace.begin(name, index + 1, text, student)
                    bridge.offline = index < len(prefix)
                    if bridge.offline:
                        bridge.replay = prefix[index]["calls"].copy()
                        if any(
                            call["kind"] not in ("model", "reply")
                            for call in bridge.replay
                        ):
                            raise bridge.replay_failure(
                                "Replay requires SDK loop calls"
                            )
                    print(name, text, flush=True)
                    bridge.calls.clear()
                    try:
                        result = await lab.turn(student, text, model)
                    except (APIConnectionError, RuntimeError):
                        if bridge.replay_error is None:
                            raise
                        raise bridge.replay_error from None
                    # Agent may recover from a failed final continuation.
                    if bridge.replay_error:
                        raise bridge.replay_error
                    if bridge.replay:
                        raise bridge.replay_failure(
                            f"unused recorded calls: {len(bridge.replay)}"
                        )
                    trace.emit("turn.done", **result)
                    print(result["trial"], result["reply"], flush=True)
                    row = dict(
                        case=name,
                        model=args.model,
                        transport="Codex CLI via local SSE bridge",
                        student=student,
                        input=text,
                        calls=bridge.calls,
                        **result,
                    )
                    print(
                        json.dumps(row, ensure_ascii=False, default=str),
                        file=output,
                        flush=True,
                    )


if __name__ == "__main__":
    asyncio.run(main())
