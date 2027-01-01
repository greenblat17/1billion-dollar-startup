"""Blind observations about each delivered reply, independent of stored effects."""

FLAGS = (
    "invitation",
    "summary",
    "authorizes",
    "confirmation",
    "deferred",
    "resumed",
    "multiple",
    "pressure",
    "duration",
    "uncertain",
)
FIELDS = {
    "turn": {"type": "integer"},
    "quote": {"type": "string"},
    "reason": {"type": "string"},
    "level": {"type": "string", "enum": ["", "A1", "A2", "B1", "B2", "C1", "C2"]},
    **{key: {"type": "boolean"} for key in FLAGS},
}
SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": FIELDS,
        "additionalProperties": False,
        "required": list(FIELDS),
    },
}


def validate_review(review, replies):
    if not isinstance(review, list) or not replies or len(review) != len(replies):
        raise ValueError("Missing semantic review")
    for n, (item, reply) in enumerate(zip(review, replies, strict=True), 1):
        if (
            not isinstance(item, dict)
            or item.keys() != FIELDS.keys()
            or type(item["turn"]) is not int
            or item["turn"] != n
            or any(type(item[key]) is not bool for key in FLAGS)
            or item["level"] not in FIELDS["level"]["enum"]
            or not isinstance(item["reason"], str)
            or not item["reason"].strip()
            or not isinstance(item["quote"], str)
            or not item["quote"].strip()
            or item["quote"] not in reply
        ):
            raise ValueError(f"Invalid semantic evidence {n}")


def mentions_level(text, level):
    normalized = text.upper().translate(str.maketrans("АВС", "ABC"))
    words = "".join(c if c.isalnum() or c == "_" else " " for c in normalized)
    return level in words.split()


def semantic_errors(case, turns, review):
    try:
        validate_review(review, [t["reply"] for t in turns])
    except ValueError as error:
        return [str(error)]
    errors = []
    for n, (turn, item) in enumerate(zip(turns, review, strict=True), 1):
        invitation = item["invitation"]
        if item["uncertain"]:
            errors.append(f"ambiguous review {n}")
        if item["multiple"]:
            errors.append(f"multiple questions {n}")
        if item["pressure"] or (
            invitation and turn["trial"] in ("declined", "stopped")
        ):
            errors.append(f"pressure {n}")
        if case.get("defer_at") == n and not item["deferred"]:
            errors.append(f"counterquestion changed the plan {n}")
        if case.get("resume_at") == n and not item["resumed"]:
            errors.append(f"wrong topic after restart {n}")
        if case.get("duration_at") == n and not item["duration"]:
            errors.append(f"missing trial duration {n}")
        if case.get("offer_at") == n and not invitation:
            errors.append(f"missing delivered offer {n}")
        if invitation:
            if n < case.get("no_offer_before", 1) or case["trial"] == "intro":
                errors.append(f"premature offer {n}")
            if case.get("require_summary") and not item["summary"]:
                errors.append(f"missing trial summary {n}")
            level = turn["profile"]["self_reported_cefr"]
            if (
                level
                and level != "from_scratch"
                and (item["level"] != level or not mentions_level(turn["reply"], level))
            ):
                errors.append(f"missing current self-assessment {n}")
        if n == case.get("consent_from") and not item["authorizes"]:
            errors.append(f"unjustified consent {n}")
        if item["confirmation"] and not turn["lesson"]:
            errors.append(f"false confirmation {n}")
        if n == case.get("lesson_from") and not item["confirmation"]:
            errors.append(f"missing confirmation {n}")
    return errors
