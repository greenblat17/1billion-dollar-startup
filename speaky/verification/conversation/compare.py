"""Blind complete pairs in both orders. The candidate is the right side after decoding."""

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from .checks import current_turn, delivery_errors, effects
from .judge import CRITERIA, JUDGE, RUBRIC_ID, evaluate, validate
from .review import FLAGS, semantic_errors, validate_review

FLOORS = (1.62, 1.62, 1.43, 1.43, 1.43, 1.00, 1.00, 1.62, 1.62)


def load(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def index(rows):
    pairs = {(r["case"]["id"], r["repeat"]): r for r in rows}
    if not pairs or len(rows) != len(pairs):
        raise ValueError("Missing or duplicate generation")
    return pairs


def match(left, right):
    a, b = index(left), index(right)
    if a.keys() != b.keys():
        raise ValueError("Unpaired cases")
    for key in sorted(a):
        original, candidate = a[key], b[key]
        if (
            original["case"] != candidate["case"]
            or original["dataset"] != candidate["dataset"]
        ):
            raise ValueError("Different inputs")
        for row in (original, candidate):
            if row["case"].get("trial") == "offered" or not all(
                map(current_turn, row["turns"])
            ):
                raise ValueError(
                    "Archived or incomplete evidence. Use the original harness SHA."
                )
        if delivery_errors(original["turns"]):
            raise ValueError("Incomplete baseline delivery")
        yield key, original, candidate


def fingerprint(left, right):
    value = json.dumps([left, right], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(value.encode()).hexdigest()


def check_final_inputs(pairs):
    cases = {}
    seen = set()
    for (name, repeat), left, right in pairs:
        if type(repeat) is not int or repeat not in range(3):
            raise ValueError("Invalid repeat")
        if cases.setdefault(name, left["case"]) != left["case"]:
            raise ValueError("Changed case between repeats")
        for row in (left, right):
            if row.get("error") or len(row["turns"]) != len(row["case"]["student"]):
                raise ValueError("Incomplete conversation")
            for turn in row["turns"]:
                identity = turn.get("turn_id")
                if not identity or identity in seen:
                    raise ValueError("Missing or repeated turn")
                seen.add(identity)
    if len(cases) != 6 or len(pairs) != 18:
        raise ValueError("Need six portraits and three repeats")
    for side in (1, 2):
        for field in ("agent", "model", "dataset", "revision"):
            values = {pair[side].get(field) for pair in pairs}
            if len(values) != 1 or not all(values):
                raise ValueError(f"Missing or mixed {field}")


def score(pairs, rows, final):
    if final:
        check_final_inputs(pairs)
        generations = {row.get("generation") for row in rows}
        if len(generations) != len(rows) or not all(generations):
            raise ValueError("Missing or repeated judgment")
        if any(row.get("judge") != JUDGE or row.get("actual") != JUDGE for row in rows):
            raise ValueError("Unexpected final judge")
    votes = {}
    report = {
        "pairs": len(pairs),
        "judgments": len(rows),
        "errors": [],
        "semantic_errors": [],
        "flips": [],
    }
    for row in rows:
        key = (row["id"], row["repeat"], row["reverse"])
        if key in votes or type(row["reverse"]) is not bool:
            raise ValueError("Duplicate or unknown order")
        votes[key] = row
    deltas = {}
    absolute = []
    baseline = []
    for (case, n), left, right in pairs:
        if not all((case, n, order) in votes for order in (False, True)):
            raise ValueError("Missing comparison order")
        both = [votes[case, n, order] for order in (False, True)]
        for row in both:
            if row.get("rubric") != RUBRIC_ID:
                raise ValueError("Missing or different rubric")
            if row["pair"] != fingerprint(left, right):
                raise ValueError("Votes do not match these transcripts")
            if "error" in row:
                raise ValueError(f"Judge error {case} {n}")
            validate(
                {"A": row["left"], "B": row["right"]}, len(left["case"]["student"])
            )
            for side, transcript in (("left", left), ("right", right)):
                validate_review(
                    row.get(side + "_review"), [t["reply"] for t in transcript["turns"]]
                )
        if issues := effects(right["case"], right["turns"]):
            report["errors"].append([case, n, issues])
        for vote in both:
            issues = semantic_errors(
                right["case"], right["turns"], vote["right_review"]
            )
            if issues:
                report["semantic_errors"].append([case, n, vote["reverse"], issues])
        for i, (a, b) in enumerate(
            zip(both[0]["right_review"], both[1]["right_review"], strict=True), 1
        ):
            if changed := [k for k in (*FLAGS, "level") if a[k] != b[k]]:
                report["flips"].append([case, n, "review", i, changed])
        if right.get("error"):
            report["errors"].append([case, n, right["error"]])
        if any(
            len(side["turns"]) != len(left["case"]["student"]) for side in (left, right)
        ):
            raise ValueError("Incomplete conversation")

        def marks(side):
            return [mean(v[side][i][0] for v in both) for i in range(9)]

        a, b = marks("left"), marks("right")
        baseline.append(a)
        absolute.append(b)
        deltas[case, n] = [y - x for x, y in zip(a, b, strict=True)]
        for i, axis in enumerate(CRITERIA):
            x, y = (row["right"][i][0] - row["left"][i][0] for row in both)
            if x * y < 0:
                report["flips"].append([case, n, axis])
    if len(votes) != len(pairs) * 2:
        raise ValueError("Unexpected judgments")

    def columns(values):
        return [mean(axis) for axis in zip(*values, strict=True)]

    before, after = columns(baseline), columns(absolute)
    report.update(before=before, after=after, delta=columns(deltas.values()))
    report["ties"] = [sum(d[i] == 0 for d in deltas.values()) for i in range(9)]
    report["by_repeat"] = {
        n: columns([values for key, values in deltas.items() if key[1] == n])
        for n in sorted({key[1] for key in deltas})
    }
    report["failed"] = []
    report["wins"] = {}
    for i, axis in enumerate(CRITERIA):
        if after[i] < FLOORS[i] or report["delta"][i] < -0.25:
            report["failed"].append(axis)
        if i in (0, 8):
            wins = []
            for j in (0, 1):
                group = sorted({k[j] for k in deltas})
                wins.append(
                    sum(
                        mean(d[i] for k, d in deltas.items() if k[j] == g) > 0
                        for g in group
                    )
                )
            report["wins"][axis] = wins
            if report["delta"][i] < 0.25 or (final and (wins[0] < 4 or wins[1] < 2)):
                report["failed"].append(axis + " gain")
    return report


def judge(pair):
    (case, n), left, right = pair
    for reverse in [bool(n % 2), not bool(n % 2)]:
        row = evaluate(
            left["case"]["student"],
            *[[t["reply"] for t in side["turns"]] for side in (left, right)],
            reverse,
        )
        yield dict(row, id=case, repeat=n, pair=fingerprint(left, right))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("votes", type=Path)
    parser.add_argument("--paid", action="store_true")
    parser.add_argument("--final", action="store_true")
    args = parser.parse_args()
    pairs = list(match(load(args.baseline), load(args.candidate)))
    if args.paid:
        if args.final:
            check_final_inputs(pairs)
        if len(pairs) > 18:
            raise SystemExit("At most 18 pairs per run")
        with args.votes.open("x") as out, ThreadPoolExecutor(max_workers=3) as pool:
            for batch in pool.map(lambda pair: list(judge(pair)), pairs):
                for row in batch:
                    print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
    rows = load(args.votes)
    print(
        "work",
        len(pairs),
        "votes",
        len(rows),
        "errors",
        sum("error" in r for r in rows),
        "USD",
        sum(r.get("usage", {}).get("cost", 0.002) for r in rows),
    )
    report = score(pairs, rows, args.final)
    print(json.dumps(report, ensure_ascii=False))
    if (
        report["errors"]
        or report["semantic_errors"]
        or report["failed"]
        or report["flips"]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
