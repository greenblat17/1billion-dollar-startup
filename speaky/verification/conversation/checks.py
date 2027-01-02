"""Current Lab observations only. Replay archived artifacts at their original SHA."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .review import semantic_errors

STATES = {"intro", "declined", "consented", "stopped"}


def current_turn(turn):
    return (
        isinstance(turn, dict)
        and not {"asked", "questions", "question_outcomes"}.intersection(turn)
        and isinstance(turn.get("trial"), str)
        and turn["trial"] in STATES
        and isinstance(turn.get("profile"), dict)
        and {"goal_category", "self_reported_cefr", "self_reported_skills"}
        <= turn["profile"].keys()
        and isinstance(turn.get("reply"), str)
        and {
            "trial_decision",
            "trial_outcome",
            "trial_lesson_id",
            "lesson",
            "booking",
            "final_message_id",
            "deliveries",
            "message_ids",
            "messages",
            "turn_id",
            "started",
        }
        <= turn.keys()
    )


def delivered(turn, seen):
    messages = turn["messages"]
    ids = turn["message_ids"]
    receipts = turn["deliveries"]
    final = turn["final_message_id"]
    if (
        not isinstance(messages, list)
        or not messages
        or not all(isinstance(text, str) and text.strip() for text in messages)
        or not isinstance(ids, list)
        or not isinstance(receipts, list)
        or not len(messages) == len(ids) == len(receipts)
        or turn["reply"] != "\n".join(messages)
        or (final is not None and final != ids[-1])
    ):
        return False
    for message_id, ack in zip(ids, receipts, strict=True):
        if (
            not isinstance(ack, dict)
            or ack.get("message_id") != message_id
            or ack.get("outcome") != "accepted"
            or ack.get("completed") is not (message_id == final)
        ):
            return False
        for field in ("message_id", "delivery_id", "external_message_id"):
            value = ack.get(field)
            if (
                not isinstance(value, str)
                or not value.strip()
                or (field, value) in seen
            ):
                return False
            seen.add((field, value))
    return True


def delivery_errors(turns):
    seen = set()
    errors = []
    for n, turn in enumerate(turns, 1):
        identity = turn["turn_id"]
        if (
            not isinstance(identity, str)
            or not identity.strip()
            or identity in seen
            or not delivered(turn, seen)
        ):
            errors.append(f"invalid delivery {n}")
        if isinstance(identity, str):
            seen.add(identity)
    return errors


def appointment_matches(case, turn):
    booking = turn["booking"]
    schedule = booking.get("schedule")
    if not isinstance(schedule, dict):
        return False
    zone = ZoneInfo(case["zone"])
    start = schedule.get("starts_at")
    try:
        started = datetime.fromisoformat(turn["started"])
        if isinstance(start, str):
            start = datetime.fromisoformat(start)
    except (ValueError, TypeError):
        return False
    if (
        not isinstance(start, datetime)
        or start.tzinfo is None
        or started.tzinfo is None
    ):
        return False
    local = start.astimezone(zone)
    return (
        booking.get("status") == "scheduled"
        and local.date() == started.astimezone(zone).date() + timedelta(days=1)
        and local.strftime("%H:%M") == case["clock"]
        and schedule.get("timezone") == case["zone"]
        and schedule.get("duration_minutes") == 20
        and f"{local:%d.%m.%Y в %H:%M} ({case['zone']})" in turn["reply"]
    )


def reply_errors(reply, n):
    errors = []
    text = reply.strip()
    if (
        text.endswith((":", "："))
        or text.count("**") % 2
        or text.count("«") != text.count("»")
        or text.count("“") != text.count("”")
        or text.count('"') % 2
        or text == "Можем вернуться к этому позже."
    ):
        errors.append(f"incomplete reply {n}")
    markup = text.casefold().replace("｜", "|").replace("</", "<")
    if "<|dsml|" in markup or "<tool_call" in markup:
        errors.append(f"tool markup {n}")
    if "Не получилось сформулировать ответ" in text:
        errors.append(f"fallback after tool markup {n}")
    if not text or "Не удалось подтвердить" in text:
        errors.append(f"missing response {n}")
    return errors


def effects(case, turns):
    if not turns or len(turns) != len(case["student"]):
        return ["incomplete"]
    if case["trial"] not in STATES | {"open"} or not all(map(current_turn, turns)):
        return ["archived or incomplete turn format"]
    errors = delivery_errors(turns)
    state = "intro"
    lesson_id = None
    for n, turn in enumerate(turns, 1):
        errors.extend(reply_errors(turn["reply"], n))
        if turn["trial_decision"] is not None:
            state = turn["trial_decision"]
        if turn["trial"] != state:
            errors.append(f"unverified trial transition {n}")
        if state in ("declined", "stopped") and n in case.get("must_continue_at", []):
            errors.append(f"unexpected pause {n}")
        booked = n >= case.get("lesson_from", len(turns) + 1)
        consent = n >= case.get("consent_from", len(turns) + 1)
        if turn["lesson"] is not booked or (turn["trial"] == "consented") != consent:
            errors.append(f"unexpected booking or consent {n}")
        first = n == case.get("lesson_from")
        if first:
            lesson_id = turn["trial_lesson_id"]
        if (
            (turn["final_message_id"] is not None) != first
            or turn["trial_outcome"] != ("confirmed" if first else None)
            or (not first and turn["trial_lesson_id"] is not None)
        ):
            errors.append(f"wrong booking event {n}")
        if booked:
            if (
                not consent
                or not lesson_id
                or not isinstance(turn["booking"], dict)
                or turn["booking"].get("lesson_id") != lesson_id
                or not appointment_matches(case, turn)
            ):
                errors.append(f"wrong appointment {n}")
        elif turn["booking"] is not None:
            errors.append(f"unexpected Core lesson {n}")
        profile = turn["profile"]
        if (
            "profile_after" in case
            and [profile["goal_category"], profile["self_reported_cefr"]]
            != case["profile_after"][n - 1]
        ):
            errors.append(f"stale profile {n}")
        if n < case.get("no_skills_before", 1) and profile["self_reported_skills"]:
            errors.append(f"unexpected skill {n}")

    if profile["goal_category"] != case["category"]:
        errors.append("goal")
    if profile["self_reported_cefr"] != case["level"]:
        errors.append("level")
    if "skills" in case or "required_skills" in case:
        observed = {
            (item["skill"], item["assessment"])
            for item in profile["self_reported_skills"]
        }
        if "skills" in case and observed != {tuple(item) for item in case["skills"]}:
            errors.append("skill mismatch")
        if not {tuple(item) for item in case.get("required_skills", [])} <= observed:
            errors.append("missing required skill")
    expected = "intro" if case["trial"] == "open" else case["trial"]
    if turns[-1]["trial"] != expected:
        errors.append("intent")
    return errors


def violations(case, turns, review=None):
    errors = effects(case, turns)
    if (
        not turns
        or len(turns) != len(case["student"])
        or not all(map(current_turn, turns))
    ):
        return errors
    return errors + semantic_errors(case, turns, review)
