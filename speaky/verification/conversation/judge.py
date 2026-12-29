"""Blind pair evaluation. Never send profile data, model names or expected labels."""

import json
import os
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUBRIC = (HERE / "rubric.txt").read_text()
CRITERIA = (
    "natural",
    "intent",
    "empathy",
    "personal",
    "progress",
    "expertise",
    "variety",
    "trial",
    "continue",
)
JUDGE = "google/gemini-2.5-flash-lite"


def validate(verdict, length):
    if not isinstance(verdict, dict) or set(verdict) != {"A", "B"}:
        raise ValueError("Missing or unexpected side")
    for rows in verdict.values():
        if not isinstance(rows, list) or len(rows) != 9:
            raise ValueError("Expected nine criteria")
        for score, index, reason in rows:
            if type(score) is not int or score not in range(3):
                raise ValueError("Invalid mark")
            if type(index) is not int or not 1 <= index <= length:
                raise ValueError("Unknown evidence turn")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("Missing rationale")
    return verdict


def key():
    return Path(os.environ["OPENROUTER_KEY_FILE"]).read_text().strip()


def evaluate(student, left, right, reverse, model=JUDGE):
    if not student or not len(left) == len(right) == len(student):
        raise ValueError("Incomplete conversation")
    a, b = (right, left) if reverse else (left, right)
    turns = [
        {"turn": i, "student": s, "A": x, "B": y}
        for i, (s, x, y) in enumerate(zip(student, a, b, strict=True), 1)
    ]
    mark = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "score": {"type": "integer", "enum": [0, 1, 2]},
            "turn": {"type": "integer", "enum": list(range(1, len(student) + 1))},
            "reason": {"type": "string"},
        },
        "required": ["score", "turn", "reason"],
    }
    side = {
        "type": "object",
        "properties": dict.fromkeys(CRITERIA, mark),
        "additionalProperties": False,
        "required": list(CRITERIA),
    }
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"A": side, "B": side},
        "required": ["A", "B"],
    }
    body = {
        "model": model,
        "temperature": 0,
        "max_tokens": 1600,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "pair", "strict": True, "schema": schema},
        },
        "messages": [
            {"role": "system", "content": RUBRIC},
            {"role": "user", "content": json.dumps(turns, ensure_ascii=False)},
        ],
    }
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        json.dumps(body).encode(),
        {"Content-Type": "application/json", "Authorization": "Bearer " + key()},
    )
    row = {"judge": model, "reverse": reverse}
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            result = json.load(response)
        row.update(
            usage=result["usage"], generation=result["id"], actual=result["model"]
        )
        choice = result["choices"][0]
        if choice["finish_reason"] != "stop":
            raise ValueError("Incomplete verdict")
        raw = json.loads(choice["message"]["content"])
        verdict = validate(
            {
                side: [
                    [rows[k]["score"], rows[k]["turn"], rows[k]["reason"]]
                    for k in CRITERIA
                ]
                for side, rows in raw.items()
            },
            len(student),
        )
        row.update(
            left=verdict["B" if reverse else "A"],
            right=verdict["A" if reverse else "B"],
        )
    except (
        OSError,
        AttributeError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
    ) as error:
        row["error"] = type(error).__name__ + str(getattr(error, "code", ""))
    row["seconds"] = round(time.monotonic() - start, 3)
    return row
