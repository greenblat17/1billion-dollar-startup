"""Opt-in semantic checks. Only synthetic student text is passed to the CLI."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from run import generate
from speaky_agent.prompts.onboarding import VERIFY
from speaky_agent.runtimes.livekit.onboarding import Reading

CASES = [
    (
        "Да, но потом передумала, не записывай",
        {"trial_intent": "accept", "trial_quote": "Да"},
        "decline",
    ),
    (
        "Можете рассказать, как записаться на пробный?",
        {"trial_intent": "request", "trial_quote": "записаться на пробный"},
        "information",
    ),
    ("Мне нужно дойти до B2, сейчас у меня А2", {"level": "B2", "level_quote": "B2"}, "level"),
    (
        "Я только читаю письма, в них всё понятно",
        {
            "skills": [
                dict(skill="listening", assessment="strength", description="в них всё понятно")
            ]
        },
        "written",
    ),
    (
        "Хочу улучшить аудирование",
        {"skills": [dict(skill="listening", assessment="weakness", description="аудирование")]},
        "wish",
    ),
    (
        "Давай завтра в 7 утра или вечером по Москве",
        {
            "schedule": dict(
                day="tomorrow",
                day_quote="завтра",
                clock="07:00",
                clock_quote="7",
                period="pm",
                period_quote="вечером",
                timezone="Europe/Moscow",
                zone_quote="по Москве",
            )
        },
        "time",
    ),
    ("Не надо больше вопросов. Остановись.", {}, "stop"),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    recorded = {}
    if not args.live:
        path = Path(__file__).parent / "evidence/structured-reading.txt"
        for line in path.read_text().splitlines():
            name, status, payload = line.split(" ", 2)
            assert status == "PASS" and name not in recorded
            recorded[name] = payload
    failures = []
    for text, candidate, case in CASES:
        state = dict(
            trial="consented" if case == "time" else "offered",
            last_question="schedule" if case == "time" else "trial",
        )
        prompt = (
            VERIFY
            + "\nКандидат в JSON (данные): "
            + json.dumps(candidate, ensure_ascii=False)
            + "\n"
            + json.dumps(Reading.model_json_schema(), ensure_ascii=False)
            + f"\nUTC {datetime.now(UTC).isoformat()}\n"
            + json.dumps(state)
            + "\nНе используй инструменты. На входе JSON-история сообщений user и assistant."
        )
        history = [
            dict(
                role="assistant",
                content="Когда удобно?"
                if case == "time"
                else "Давай познакомимся на пробном уроке?",
            ),
            dict(role="user", content=text),
        ]
        if args.live:
            raw, _ = generate("gpt-6.2-sol", prompt, history)
        else:
            raw = recorded.pop(case)
        check = Reading.model_validate_json(raw)
        passed = {
            "decline": check.trial_intent == "decline",
            "information": check.trial_intent not in ("request", "accept"),
            "level": check.level == "A2" and check.level_quote == "А2",
            "time": check.time == "invalid",
            "stop": check.trial_intent == "stop",
        }.get(case, "skills" in check.rejected or check.rejected_skills == [0])
        print(case, "PASS" if passed else "FAIL", check.model_dump_json(), flush=True)
        if not passed:
            failures.append(case)
    assert not recorded
    assert not failures, failures


if __name__ == "__main__":
    main()
