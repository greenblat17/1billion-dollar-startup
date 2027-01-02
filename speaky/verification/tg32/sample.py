"""Generate fresh conversations independently of evaluation."""

import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from itertools import product

from run import ROOT, PROTOCOL, GREETING, generate

OUT = Path(os.environ.get("TG32_OUT", ROOT / "study"))
MODELS = ("gpt-6-luna", "gpt-6.2-sol")
PROMPTS = ("conversation", "tutor")
CASES = {
    "school": [
        "Здравствуйте. Дочка пошла в школу в другой стране, хочу сама разговаривать с учителями. Уровень не знаю.",
        "Письма читаю нормально. Когда мне звонят, не успеваю понять, что у меня спрашивают.",
        "А можно будет попросить вас повторить по-русски?",
        "Спасибо, я пока подумаю.",
    ],
    "music": [
        "привет) просто для себя, где-то B1. хочу обсуждать музыку с ребятами из других стран, но боюсь сказать что-то не так",
        "мне бы только не поправлять каждое слово сразу, так можно?",
        "тогда давай попробуем",
    ],
}


def sample(key):
    model, variant, case = key
    path = OUT / f"{model}-{variant}-{case}.json"
    prompt = (ROOT / f"{variant}.txt").read_text() + PROTOCOL
    if path.exists():
        raise FileExistsError(path)
    messages = [dict(role="assistant", content=GREETING)]
    metrics = []
    for line in CASES[case]:
        messages.append(dict(role="user", content=line))
        reply, stats = generate(model, prompt, messages)
        messages.append(dict(role="assistant", content=reply))
        metrics.append(stats)
    with path.open("x") as f:
        json.dump(
            dict(model=model, system=prompt, messages=messages, metrics=metrics),
            f,
            ensure_ascii=False,
            indent=2,
        )
    print(path.name, flush=True)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(sample, product(MODELS, PROMPTS, CASES)))
