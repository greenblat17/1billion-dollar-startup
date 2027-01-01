"""Blind pairwise checks. Keys and provenance stay outside the model input."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from itertools import product

from run import ROOT, GREETING, PROTOCOL, generate
from sample import MODELS, PROMPTS, CASES, OUT

MODEL = "gpt-6-luna"


def load(path):
    return json.loads(path.read_text())


def references():
    doc = (ROOT.parent.parent / "docs/tg-32-onboarding-dialogues.md").read_text()
    dialogs = []
    for block in re.split(r"^### \d+\. ", doc, flags=re.M)[1:]:
        turns = re.findall(r"^\*\*(.+?):\*\* (.+)$", block, re.M)
        assert all(
            (role == "Саша") == (i % 2 == 0) for i, (role, _) in enumerate(turns)
        )
        dialogs.append([t.replace("<br>", "\n") for _, t in turns])
    assert len(dialogs) == 15
    return dialogs


def text(messages):
    assert all(
        m["role"] == ("user" if i % 2 else "assistant") for i, m in enumerate(messages)
    )
    return [m["content"] for m in messages]


def pairs(group):
    refs = references()
    if group == "control":
        defects = load(ROOT / "defects.json")
        for i, (good, (index, bad)) in enumerate(zip(refs, defects, strict=True)):
            assert index % 2 == 0 and good[index] != bad
            changed = good.copy()
            changed[index] = bad
            yield str(i + 1), good, changed
    elif group == "archive":
        for variant in ("principles", "examples", "minimal", "conversation"):
            chats = load(ROOT / f"work-{variant}.json")["dialogues"]
            yield variant, refs[1], text(next(iter(chats.values()))["messages"][1:])
        yield "same", refs[2], refs[2]
        for n in ("01", "02"):
            yield (
                n,
                *(
                    text(
                        load(ROOT / f"calibration/{n}/{v}.json")["dialogues"]["chat"][
                            "messages"
                        ]
                    )
                    for v in "AB"
                ),
            )
    elif group == "fresh":
        for case in CASES:
            chats = {}
            for model, prompt in product(MODELS, PROMPTS):
                data = load(OUT / f"{model}-{prompt}-{case}.json")
                assert (
                    data["model"] == model
                    and data["system"]
                    == (ROOT / f"{prompt}.txt").read_text() + PROTOCOL
                )
                assert len(data["metrics"]) == len(CASES[case])
                chat = text(data["messages"])
                assert chat[0] == GREETING
                assert (
                    chat[1::2] == CASES[case] and len(chat) == 2 * len(CASES[case]) + 1
                )
                chats[model, prompt] = chat
            for model in MODELS:
                yield f"{case}-{model}", *(chats[model, p] for p in PROMPTS)
            for prompt in PROMPTS:
                yield f"{case}-{prompt}", *(chats[m, prompt] for m in MODELS)
    else:
        raise ValueError(group)


def batch(job):
    group, start, reverse, rows, live, isolated = job
    prefix = "single-" if isolated else ""
    path = OUT / f"{prefix}{group}-{start}-{reverse}.json"
    order = [(start + i + reverse) % 2 for i in range(len(rows))]
    inputs = [
        dict(zip("AB", (b, a) if flip else (a, b)))
        for (_, a, b), flip in zip(rows, order)
    ]
    system = (ROOT / "judge.txt").read_text()
    if isolated:
        system += (ROOT / "isolated.txt").read_text()
    if live and not path.exists():
        OUT.mkdir(exist_ok=True, parents=True)
        answer, metrics = generate(MODEL, system, inputs)
        with path.open("x") as f:
            json.dump(
                dict(
                    model=MODEL,
                    system=system,
                    inputs=inputs,
                    answer=answer,
                    metrics=metrics,
                ),
                f,
                ensure_ascii=False,
                indent=2,
            )
    data = load(path)
    assert (
        data["system"] == system and data["inputs"] == inputs and data["model"] == MODEL
    )
    results = json.loads(data["answer"])
    decisions = {}
    for row, pair, flip, r in zip(rows, inputs, order, results, strict=True):
        pick = r["pick"]
        assert pick in ("A", "B", "tie") and r["reason"].strip()
        quote = r["quote"]
        if pick == "tie":
            assert not quote
            winner = "tie"
        else:
            loser = pair["B" if pick == "A" else "A"]
            winner = ("first", "second")[(pick == "B") ^ flip]
            if not quote or not any(quote in t for t in loser[::2]):
                winner = "invalid"
        decisions[(group, row[0])] = (reverse, winner, quote, r["reason"])
    return decisions


def report(results):
    by_pair = {}
    for batch_results in results:
        for key, (reverse, winner, quote, reason) in batch_results.items():
            by_pair.setdefault(key, []).append(winner)
            print(*key, reverse, winner, quote, reason)
    for group in dict.fromkeys(k[0] for k in by_pair):
        pairs_in_group = [v for (g, _), v in by_pair.items() if g == group]
        assert all(len(v) == 2 for v in pairs_in_group)
        stable = [a for a, b in pairs_in_group if a == b and a != "invalid"]
        print(
            group,
            "pairs",
            len(pairs_in_group),
            "invalid judgments",
            sum(v.count("invalid") for v in pairs_in_group),
            "consistent",
            len(stable),
            "including ties",
            stable.count("tie"),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live", action="store_true", help="Generate missing judgments via Codex"
    )
    parser.add_argument("groups", nargs="+", choices=("control", "archive", "fresh"))
    parser.add_argument("--single", action="store_true")
    args = parser.parse_args()
    size = 1 if args.single else 3
    jobs = []
    for group in args.groups:
        rows = list(pairs(group))
        jobs.extend(
            (group, i, r, rows[i : i + size], args.live, args.single)
            for i in range(0, len(rows), size)
            for r in (0, 1)
        )
    with ThreadPoolExecutor(3) as pool:
        report(pool.map(batch, jobs))
