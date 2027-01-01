"""Check the saved experiment's provenance and completeness, never its wording."""

import json

from run import PROTOCOL, ROOT, VARIANTS


def main():
    cases = json.loads((ROOT / "cases.json").read_text(encoding="utf-8"))
    work = {
        "chat": [
            "/start",
            "для работы, B1. На созвонах всё понимаю, но долго подбираю слова",
            "а камеру надо включать?",
            "давай попробуем",
        ]
    }
    batches = [("", cases), ("work-", work)]
    for prefix, scenarios in batches:
        for variant in VARIANTS:
            check_run(prefix, variant, scenarios)


def check_run(prefix, variant, cases):
    run = json.loads((ROOT / f"{prefix}{variant}.json").read_text(encoding="utf-8"))
    prompt = (ROOT / f"{variant}.txt").read_text(encoding="utf-8")
    assert run["variant"] == variant and run["system"] == prompt + PROTOCOL
    assert run["dialogues"].keys() == cases.keys()
    metrics = []
    for name, lines in cases.items():
        dialogue = run["dialogues"][name]
        messages = dialogue["messages"]
        assert len(dialogue["metrics"]) == len(lines)
        assert [m["role"] for m in messages] == ["user", "assistant"] * len(lines)
        assert [m["content"] for m in messages[::2]] == lines
        assert all(m["content"] for m in messages[1::2])
        metrics.extend(dialogue["metrics"])
    print(
        prefix + variant,
        run["model"],
        len(metrics),
        round(sum(m["seconds"] for m in metrics), 3),
    )
    for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
        print(key, sum(m["usage"][key] for m in metrics))


if __name__ == "__main__":
    main()
