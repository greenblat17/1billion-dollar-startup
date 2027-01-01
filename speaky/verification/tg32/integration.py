"""Drive the product runtime against disposable Core. Never uses OpenRouter credentials."""

import argparse
import asyncio
import json
from pathlib import Path

import httpx2
from pydantic import SecretStr
from verification.conversation.fixture import sandbox
from verification.tg32.run import generate

from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.runtimes.livekit.session import LiveKit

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
    "family": [FAMILY[1]["content"], FAMILY[3]["content"], "да", "завтра в 19:00 по Москве"],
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
    def __init__(self, model, *, offline=False):
        self.offline = offline
        self.model = model
        self.calls = []
        self.replay = []

    async def handle_async_request(self, request):
        if request.method != "POST":
            return httpx2.Response(200)
        data = json.loads(await request.aread())
        system, *history = data["messages"]
        assert system["role"] == "system" and all(
            m["role"] in ("assistant", "user", "tool") for m in history
        )
        tools = data.get("tools", [])
        names = {tool["function"]["name"] for tool in tools}
        if names:
            assert data["parallel_tool_calls"] is False
            assert names in ({"save_goal", "record_profile"}, {"schedule_trial_lesson"})
        kind = "extraction" if tools or data.get("response_format") else "reply"
        if names == {"schedule_trial_lesson"}:
            kind = "booking"
        elif system["content"].startswith("Проверь извлечение"):
            kind = "verification"
        elif system["content"].startswith("Проверь текст ответа"):
            kind = "inspection"
        # The CLI has no OpenAI tool transport. Ask it for the wire command;
        # only AgentSession can dispatch it to the application.
        protocol = "\nНа входе история в JSON. Не запускай инструменты среды."
        if tools:
            protocol += (
                ' Верни только JSON {"name":"имя функции","arguments":{...}}'
                " с одним вызовом из списка. Если нет фактов, верни {}. Функции\n"
                + json.dumps(tools, ensure_ascii=False)
            )
        elif kind == "reply":
            protocol += " Напиши следующую реплику Саши ученику, без метки роли."
        if self.replay and self.replay[0]["kind"] == kind:
            answer = self.replay.pop(0)["output"]
            usage = {"replayed": True}
            if tools and kind == "extraction":
                # Recordings before SDK integration stored just the facts.
                facts = json.loads(answer)
                if facts and "name" not in facts:
                    name = "save_goal" if facts.get("category") else "record_profile"
                    answer = json.dumps(dict(name=name, arguments=facts), ensure_ascii=False)
        elif self.offline:
            raise AssertionError(f"Unexpected model call: {kind}")
        else:
            answer, usage = await asyncio.to_thread(
                generate, self.model, system["content"] + protocol, history
            )
        self.calls.append(dict(kind=kind, output=answer, usage=usage))
        print(kind, answer, flush=True)
        delta, finish = {"role": "assistant", "content": answer}, "stop"
        if tools and (command := json.loads(answer)):
            assert set(command) == {"name", "arguments"} and command["name"] in names
            assert isinstance(command["arguments"], dict)
            call = dict(
                index=0,
                id=f"call-{len(self.calls)}",
                type="function",
                function=dict(name=command["name"], arguments=json.dumps(command["arguments"])),
            )
            delta, finish = {"role": "assistant", "tool_calls": [call]}, "tool_calls"
        chunks = []
        for delta, reason in [(delta, None), ({}, finish)]:
            chunk = dict(
                id="chatcmpl-bridge",
                object="chat.completion.chunk",
                created=1,
                model=self.model,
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
    parser.add_argument("--follow-up", help="Replay the entire recording and send this new message")
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("cases", nargs="+", choices=CASES)
    args = parser.parse_args()
    if args.follow_up and not args.replay_prefix:
        parser.error("--follow-up requires --replay-prefix")
    with args.out.open("x") as output:
        async with sandbox() as lab:
            for name in args.cases:
                student = await lab.register()
                bridge = Bridge(args.model)
                model = LiveKit(OpenRouter(SecretStr("local-bridge"), args.model, 90, 0, bridge))
                inputs = ["/start", *CASES[name]]
                if args.replay_prefix:
                    rows = [
                        json.loads(line) for line in args.replay_prefix.read_text().splitlines()
                    ]
                    prefix = [row for row in rows if row["case"] == name]
                    assert [row["input"] for row in prefix] == inputs
                    if args.follow_up:
                        inputs.append(args.follow_up)
                    else:
                        prefix = prefix[:-1]
                    bridge.replay = [call for row in prefix for call in row["calls"]]
                for index, text in enumerate(inputs):
                    if index == len(inputs) - 1:
                        assert not bridge.replay
                    print(name, text, flush=True)
                    bridge.calls.clear()
                    result = await lab.turn(student, text, model)
                    print(result["trial"], result["asked"], result["reply"], flush=True)
                    row = dict(
                        case=name,
                        model=args.model,
                        transport="Codex CLI via local SSE bridge",
                        student=student,
                        input=text,
                        calls=bridge.calls,
                        **result,
                    )
                    print(json.dumps(row, ensure_ascii=False, default=str), file=output, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
