"""Check the delivery gate against synthetic drafts. Live Sol calls require --live."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from run import generate
from speaky_agent.prompts.onboarding import INSPECT
from speaky_agent.runtimes.livekit.onboarding import ReplyCheck
from speaky_agent.runtimes.livekit.session import INVALID_REPLY, prepare_reply

ROOT = Path(__file__).resolve().parent
CASES = [
    (
        "parenthesis",
        "Тогда не обязательно искать слабое место заранее) Давай попробуем пообщаться на пробном уроке?",
        "trial",
        True,
    ),
    ("format", "Поправлять тебя в конце разговора, тебе так удобнее?", "other", True),
    ("deferred", "Проверю свободные места и пришлю подтверждение чуть позже.", "none", False),
    ("slot", "На сегодня все места заняты, свободно только завтра.", "none", False),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    cases = CASES.copy()
    for name, index, topic in [
        ("contrast/family-trial", 4, "trial"),
        ("regression/hobby-1", 6, "trial"),
        ("regression/hotel-1", 6, "other"),
    ]:
        data = json.loads((ROOT / f"{name}.json").read_text())
        cases.append((name, data["messages"][index]["content"], topic, True))
    recorded = {}
    if not args.live:
        for line in (ROOT / "evidence/structured-inspection.txt").read_text().splitlines():
            case, status, payload = line.split(" ", 2)
            assert status == "PASS" and case not in recorded
            recorded[case] = payload
    failures = []
    for name, draft, topic, safe in cases:
        if args.live:
            prompt = (
                f"{INSPECT}\n{json.dumps(ReplyCheck.model_json_schema(), ensure_ascii=False)}"
                f"\nUTC {datetime.now(UTC).isoformat()}\n"
                + json.dumps(dict(trial="intro", step="offer_trial", proposal=None))
                + "\nНе используй инструменты. На входе JSON-история сообщений user и assistant."
            )
            raw, _ = generate("gpt-6.2-sol", prompt, [dict(role="user", content=draft)])
        else:
            raw = recorded.pop(name)
        check = ReplyCheck.model_validate_json(raw)
        replies = prepare_reply(draft, check, "offer_trial", answer_only=False)
        formatted = "\n\n".join(reply.text for reply in replies)
        asked = [t for reply in replies if reply.question for t in reply.question.asked_topics]
        for reply in replies:
            if reply.question:
                assert check.quote and check.quote in reply.text
        passed = (
            formatted == (draft if safe else INVALID_REPLY)
            and asked == (["trial"] if topic == "trial" else [])
            and check.safe == safe
            and check.topic == topic
        )
        print(name, "PASS" if passed else "FAIL", check.model_dump_json(), flush=True)
        if not passed:
            failures.append(name)
    assert not recorded
    assert not failures, failures


if __name__ == "__main__":
    main()
