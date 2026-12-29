"""Run only on synthetic reference dialogues."""

import argparse
import json
from statistics import mean

from .judge import HERE, evaluate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--paid", action="store_true", required=True)
    parser.add_argument("--limit", type=int, default=8)
    args = parser.parse_args()
    anchors = json.loads((HERE / "anchors.json").read_text())
    spent = errors = pairs = 0
    for i, case in enumerate(anchors[: args.limit]):
        for reverse in (bool(i % 2), not bool(i % 2)):
            if spent >= 0.016:
                raise SystemExit("Calibration spending limit")
            row = evaluate(case["student"], case["strong"], case["weak"], reverse)
            row["id"] = case["id"]
            print(json.dumps(row, ensure_ascii=False), flush=True)
            spent += row.get("usage", {}).get("cost", 0.002)
            errors += "error" in row
            if "error" not in row:
                pairs += mean(x[0] for x in row["left"]) > mean(
                    x[0] for x in row["right"]
                )
    print(json.dumps(dict(preferred=pairs, errors=errors, usd=spent)))
    if errors or pairs != 2 * len(anchors[: args.limit]) or not pairs:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
