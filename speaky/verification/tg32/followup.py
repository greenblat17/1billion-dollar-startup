"""Targeted regression probes. Reuse the original histories up to the risky turn."""

import json
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from run import ROOT, PROTOCOL, GREETING, generate
from sample import CASES, MODELS, OUT

EXTRA = """
После «Здравствуйте» или «вы» обращайся на «вы» до явного предложения перейти на «ты», даже если сама начала на «ты».
Перед уточнением времени проверь, что ученик согласился именно на пробный урок. Если вы обсуждали только способ исправления ошибок и пробный ещё не предложен, предложи его. При приглашении коротко объясни, что это около 20 минут голосом, можно попросить помощи на русском.
"""


def probe(key):
    model, case = key
    path = OUT / f"probe-{model}-{case}.json"
    if path.exists():
        raise FileExistsError(path)
    source = json.loads((OUT / "gpt-6-luna-tutor-music.json").read_text())
    history = (
        source["messages"][:-1]
        if case == "music"
        else [
            dict(role="assistant", content=GREETING),
            dict(role="user", content=CASES["school"][0]),
        ]
    )
    prompt = (ROOT / "tutor.txt").read_text() + EXTRA + PROTOCOL
    answer, stats = generate(model, prompt, history)
    print(model, case, answer, flush=True)
    with path.open("x") as f:
        json.dump(
            dict(
                model=model,
                system=prompt,
                history=history,
                answer=answer,
                metrics=stats,
            ),
            f,
            ensure_ascii=False,
            indent=2,
        )


if __name__ == "__main__":
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(probe, product(MODELS, CASES)))
