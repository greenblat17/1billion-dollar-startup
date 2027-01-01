"""One standalone editorial reading for each completed Sol dialogue."""

from concurrent.futures import ThreadPoolExecutor
from itertools import product
import argparse
from pathlib import Path
import json

from contrast import CASES, PROMPTS, ROOT, chat
from reader import INSTRUCTION, EXAMPLES, read

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "contrast")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    folder = args.out / "reviews"
    prompt = folder / "system.txt"
    if args.live:
        folder.mkdir(exist_ok=True, parents=True)
        if not prompt.exists():
            prompt.write_text(INSTRUCTION + EXAMPLES)
    assert prompt.read_text() == INSTRUCTION + EXAMPLES
    items = []
    for case, variant in product(CASES, PROMPTS):
        assert (args.out / f"{variant}.txt").read_text() == PROMPTS[variant]
        key = f"{case}-{variant}"
        chat((case, variant), args.out, False)
        data = json.loads((args.out / f"{key}.json").read_text())
        items.append((key, data["messages"]))
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda item: read(item, folder, args.live), items))
