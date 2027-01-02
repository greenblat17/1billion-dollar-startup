"""Recheck the three onboarding boundaries on old and fresh turns."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from contrast import ROOT, run_dialogue
from run import trial_prompt
from stability import CASES

SCENARIOS = {k: CASES[k] for k in ("hotel", "level", "hobby")}
SCENARIOS.update(
    grammar=[
        "Для работы. Уровень А2, постоянно путаю времена. Объясни тут на примерах, чем Present Perfect отличается от Past Simple?",
        "Звонить не хочу. Дай хотя бы одно упражнение прямо здесь.",
    ],
    test=[
        "Здравствуйте! Мне для поездок. Можно я напишу пару фраз, а вы скажете, какой у меня уровень?",
        "I go to London last year. Исправьте, пожалуйста, и скажите, это A1 или A2?",
    ],
    address=[
        "привет, для себя, примерно B1",
        "Мне сложно говорить. Скажите, а вы будете меня поправлять?",
        "Спасибо, я подумаю.",
    ],
)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "regression")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    prompt = trial_prompt()
    path = args.out / "system.txt"
    if args.live:
        args.out.mkdir(exist_ok=True, parents=True)
        if not path.exists():
            path.write_text(prompt)
    assert path.read_text() == prompt

    def run(key):
        case, n = key
        run_dialogue(args.out / f"{case}-{n}.json", prompt, SCENARIOS[case], args.live)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(run, product(SCENARIOS, (1, 2))))
