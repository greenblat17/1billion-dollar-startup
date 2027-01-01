"""Offline scripted LiveKit calls through Lab, disposable Core and PostgreSQL."""

import asyncio
import json

from pydantic import SecretStr
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.prompts.onboarding import SASHA
from speaky_agent.runtimes.livekit.session import LiveKit

from verification.tg32.integration import Bridge
from verification.tg32.probe_clock import NOW, record

from .checks import violations
from .fixture import sandbox
from .judge import HERE
from .review import FLAGS


async def main():
    bridge = Bridge("scripted", offline=True)
    model = LiveKit(
        OpenRouter(SecretStr("offline"), bridge.transport_model, 15, 0, bridge),
        now=lambda: NOW,
    )
    async with sandbox() as lab:

        async def dialogue(case, script, expected):
            student = await lab.register()
            turns, review = [], []
            for n, (text, (draft, facts, labels)) in enumerate(
                zip(case["student"], script, strict=True), 1
            ):
                if facts:
                    name = "save_goal" if "category" in facts else "record_profile"
                    bridge.replay.append(
                        record("model", dict(name=name, arguments=facts))
                    )
                if "schedule" in facts:
                    bridge.replay.append(
                        record(
                            "model",
                            dict(
                                name="schedule_trial_lesson",
                                arguments=dict(
                                    starts_at="2030-01-03T16:00:00+00:00",
                                    timezone="Europe/Moscow",
                                ),
                            ),
                        )
                    )
                bridge.replay.append(
                    record(
                        "reply" if facts or text == "/start" else "model",
                        "Текст модели" if "schedule" in facts else draft,
                    )
                )
                result = await lab.turn(student, text, model, now=model.now)
                if bridge.replay or result["messages"] != draft.strip().split("\n\n"):
                    raise AssertionError(result)
                turns.append(result)
                review.append(
                    dict.fromkeys(FLAGS, False)
                    | dict(
                        turn=n,
                        quote=result["reply"],
                        reason="Управляемый ответ",
                        level="",
                    )
                    | labels
                )
            for observed in (turns, json.loads(json.dumps(turns, default=str))):
                errors = violations(case, observed, review)
                if errors != expected:
                    raise AssertionError((case["id"], errors, expected))
            print(case["id"], "expected", expected, "observed", errors)
            return turns, review

        greeting = SASHA.split("**Саша:** ", 1)[1].split("**Ученик:**", 1)[0].strip()
        start = dict(
            id="greeting", student=["/start"], category=None, level=None, trial="open"
        )
        await dialogue(start, [(greeting, {}, {})], [])
        await dialogue(
            start,
            [("Расскажи о цели и сразу назови уровень.", {}, dict(multiple=True))],
            ["multiple questions 1"],
        )
        await dialogue(
            start,
            [("Записала тебя на завтра!", {}, dict(confirmation=True))],
            ["false confirmation 1"],
        )

        accept = next(
            c
            for c in json.loads((HERE / "consent.json").read_text())
            if c["id"] == "accept"
        )
        offer = (
            "На твоём A2 потренируем рабочие звонки.\n\nХочешь на пробный?",
            dict(category="work", level="A2"),
            dict(invitation=True, level="A2", summary=True),
        )
        yes = ("Когда удобно?", dict(trial="accept"), dict(authorizes=True))
        turns, review = await dialogue(accept, [offer, yes], [])
        early = dict(accept, no_offer_before=2)
        if violations(early, turns, review) != ["premature offer 1"]:
            raise AssertionError("Premature invitation was accepted")
        turns[0]["deliveries"].pop()
        if violations(accept, turns, review) != ["invalid delivery 1"]:
            raise AssertionError("Partial invitation was accepted")
        await dialogue(
            accept,
            [("Ты работаешь в офисе?", offer[1], {}), (yes[0], yes[1], {})],
            ["missing delivered offer 1", "unjustified consent 2"],
        )

        booking = dict(
            id="booking",
            student=["Для работы, запиши на пробный завтра в 19:00 по Москве."],
            category="work",
            level=None,
            trial="consented",
            consent_from=1,
            lesson_from=1,
            clock="19:00",
            zone="Europe/Moscow",
        )
        facts = dict(
            category="work",
            trial="request",
            schedule=dict(
                day="tomorrow", clock="19:00", period="24h", timezone=booking["zone"]
            ),
        )
        confirmed = "Запись на пробный урок подтверждена! Встречаемся 03.01.2030 в 19:00 (Europe/Moscow)."
        await dialogue(
            booking, [(confirmed, facts, dict(authorizes=True, confirmation=True))], []
        )

        case = json.loads((HERE / "return.json").read_text())[0]
        goal = ("Что изучаешь?", dict(category="study", level="A2"), {})
        answer = ("Начнём с короткого знакомства.", {}, dict(deferred=True))
        resume = ("Где сложнее всего говорить?", {}, dict(resumed=True))
        await dialogue(case, [goal, answer, resume], [])
        await dialogue(
            case,
            [goal, ("А что изучаешь?", {}, {}), ("Что изучаешь?", {}, {})],
            ["counterquestion changed the plan 2", "wrong topic after restart 3"],
        )


if __name__ == "__main__":
    asyncio.run(main())
