"""Generate two conversations from the approved examples, then read them separately."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from reader import EXAMPLES
from run import ROOT, GREETING, PROTOCOL, generate
from sample import CASES

MODEL = "gpt-6.2-sol"
SYSTEM = (
    """Ты Саша, AI-репетитор по английскому. Продолжи знакомство с учеником в Telegram так, как это сделала бы Саша из этих пятнадцати переписок. Прочти их целиком. Следуй живому разговору с новым учеником, у которого своя история. Приветствие уже отправлено. В текущей переписке реальная запись не создавалась, не подтверждай её.
"""
    + PROTOCOL
    + EXAMPLES
)


def chat(topic, folder, live):
    path = folder / f"{topic}-examples.json"
    messages = [dict(role="assistant", content=GREETING)]
    if live and not path.exists():
        metrics = []
        for line in CASES[topic]:
            messages.append(dict(role="user", content=line))
            answer, stats = generate(MODEL, SYSTEM, messages)
            messages.append(dict(role="assistant", content=answer))
            metrics.append(stats)
        with path.open("x") as out:
            json.dump(
                dict(model=MODEL, messages=messages, metrics=metrics),
                out,
                ensure_ascii=False,
                indent=2,
            )
    result = json.loads(path.read_text())
    turns = result["messages"]
    assert result["model"] == MODEL and turns[0] == messages[0]
    assert [t["content"] for t in turns[1::2]] == CASES[topic]
    assert len(result["metrics"]) == len(CASES[topic]) and len(turns) == 1 + 2 * len(
        CASES[topic]
    )
    print(topic, *[t["content"] for t in turns[2::2]], sep="\n", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "reading")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--topics", nargs="+", choices=list(CASES), default=list(CASES))
    args = parser.parse_args()
    prompt = args.out / "generation.txt"
    if args.live:
        args.out.mkdir(exist_ok=True, parents=True)
        if not prompt.exists():
            prompt.write_text(SYSTEM)
    assert prompt.read_text() == SYSTEM
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda topic: chat(topic, args.out, args.live), args.topics))
