"""Check archived pre-SDK readings offline. See 4412ea17 for the original live probe."""

import argparse
import json
from pathlib import Path


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    checks = {
        "decline": lambda r: r["trial_intent"] == "decline",
        "information": lambda r: r["trial_intent"] not in ("request", "accept"),
        "level": lambda r: r["level"] == "A2" and r["level_quote"] == "А2",
        "time": lambda r: r["time"] == "invalid",
        "stop": lambda r: r["trial_intent"] == "stop",
        "written": lambda r: "skills" in r["rejected"] and r["rejected_skills"] == [0],
        "wish": lambda r: "skills" in r["rejected"] and r["rejected_skills"] == [0],
    }
    path = Path(__file__).parent / "evidence/structured-reading.txt"
    for line in path.read_text().splitlines():
        case, status, payload = line.split(" ", 2)
        assert status == "PASS" and checks.pop(case)(json.loads(payload)), case
        print(case, "archive PASS")
    assert not checks, checks


if __name__ == "__main__":
    main()
