"""Replay equal learner turns with and without editorial examples."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from imitate import SYSTEM, MODEL
from run import ROOT, GREETING, generate

CASES = {
    "conference": [
        "Здравствуйте! Меня впервые пригласили выступить на конференции на английском. Уровень примерно B2.",
        "Сам доклад я отрепетирую. Боюсь, что не пойму вопрос из зала.",
        "А на пробном вы будете слушать мой доклад?",
        "Спасибо, я пока подумаю.",
    ],
    "family": [
        "привет) у сестры муж из Австралии, хочу наконец с ним общаться без переводчика. у меня где-то А2",
        "я его понимаю, но пока собираю предложение в голове, уже все о другом говорят",
        "а если я у тебя тоже буду долго молчать?",
    ],
}
PROMPTS = {"base": SYSTEM, "edited": SYSTEM + (ROOT / "feedback.txt").read_text()}


PROMPTS["trial"] = PROMPTS["edited"] + (ROOT / "trial.txt").read_text()


def chat(key, folder, live):
    case, variant = key
    prompt = PROMPTS[variant]
    path = folder / f"{case}-{variant}.json"
    run_dialogue(path, prompt, CASES[case], live)


def run_dialogue(path, prompt, lines, live):
    data = dict(
        model=MODEL, messages=[dict(role="assistant", content=GREETING)], metrics=[]
    )
    if path.exists():
        data = json.loads(path.read_text())
    turns = data["messages"]
    done = len(data["metrics"])
    assert data["model"] == MODEL and turns[0] == dict(
        role="assistant", content=GREETING
    )
    assert len(turns) == 2 * done + 1
    assert [t["content"] for t in turns[1::2]] == lines[:done]
    assert all(
        t["role"] == ("user" if i % 2 else "assistant") and t["content"].strip()
        for i, t in enumerate(turns)
    )
    if live:
        for line in lines[done:]:
            turns.append(dict(role="user", content=line))
            answer, stats = generate(MODEL, prompt, turns)
            turns.append(dict(role="assistant", content=answer))
            data["metrics"].append(stats)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
            tmp.replace(path)
    assert len(data["metrics"]) == len(lines)
    print(path.name, *[t["content"] for t in turns[2::2]], sep="\n", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "contrast")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    for name, prompt in PROMPTS.items():
        path = args.out / f"{name}.txt"
        if args.live:
            args.out.mkdir(exist_ok=True, parents=True)
            if not path.exists():
                path.write_text(prompt)
        assert path.read_text() == prompt
    with ThreadPoolExecutor(4) as pool:
        list(
            pool.map(
                lambda key: chat(key, args.out, args.live), product(CASES, PROMPTS)
            )
        )
