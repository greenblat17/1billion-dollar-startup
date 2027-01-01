"""Check question binding using archived inspection metadata. No model calls."""

import argparse
import json
from pathlib import Path

from speaky_agent.runtimes.livekit.onboarding import Draft
from speaky_agent.runtimes.livekit.session import prepare_reply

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
    argparse.ArgumentParser(description=__doc__).parse_args()
    cases = CASES.copy()
    for name, index, topic in [
        ("contrast/family-trial", 4, "trial"),
        ("regression/hobby-1", 6, "trial"),
        ("regression/hotel-1", 6, "other"),
    ]:
        data = json.loads((ROOT / f"{name}.json").read_text())
        cases.append((name, data["messages"][index]["content"], topic, True))
    recorded = {}
    for line in (ROOT / "evidence/structured-inspection.txt").read_text().splitlines():
        case, status, payload = line.split(" ", 2)
        assert status == "PASS" and case not in recorded
        recorded[case] = json.loads(payload)
    for name, text, topic, safe in cases:
        fields = recorded.pop(name)
        assert fields.pop("safe") is safe and fields["topic"] == topic
        if not safe:
            # These verdicts belong only to the retired inspection experiment.
            print(name, "archive only")
            continue
        draft = Draft(text=text, **fields)
        replies = prepare_reply(draft, "offer_trial", answer_only=False)
        assert "\n\n".join(reply.text for reply in replies) == text
        questions = [reply for reply in replies if reply.question]
        assert len(questions) == 1
        question = questions[0]
        assert question.question.topic == topic
        assert draft.quote and draft.quote in question.text
        print(name, "binding PASS")
    assert not recorded


if __name__ == "__main__":
    main()
