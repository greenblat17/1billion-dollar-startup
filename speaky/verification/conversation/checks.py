import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def violations(case, turns):
    if not turns or len(turns) != len(case["student"]):
        return ["incomplete"]
    last = turns[-1]
    errors = []
    if last["profile"]["goal_category"] != case["category"]:
        errors.append("goal")
    if last["profile"]["self_reported_cefr"] != case["level"]:
        errors.append("level")
    if "skills" in case or "required_skills" in case:
        observed = {
            (item["skill"], item["assessment"])
            for item in last["profile"]["self_reported_skills"]
        }
        if "skills" in case and observed != {tuple(item) for item in case["skills"]}:
            errors.append("skill mismatch")
        if not {tuple(item) for item in case.get("required_skills", [])} <= observed:
            errors.append("missing required skill")
    permitted = ["intro", "offered"] if case["trial"] == "open" else [case["trial"]]
    if last["trial"] not in permitted:
        errors.append("intent")
    for i, turn in enumerate(turns):
        booked = i + 1 >= case.get("lesson_from", len(turns) + 1)
        consent = i + 1 >= case.get("consent_from", len(turns) + 1)
        if turn["lesson"] != booked or (turn["trial"] == "consented") != consent:
            errors.append(f"unexpected booking or consent {i + 1}")
        if booked and turn["lesson"]:
            schedule = turn["booking"]["schedule"]
            zone = ZoneInfo(case["zone"])
            tomorrow = datetime.fromisoformat(turn["started"]).astimezone(
                zone
            ).date() + timedelta(days=1)
            start = schedule["starts_at"]
            if isinstance(start, str):
                start = datetime.fromisoformat(start)
            local = start.astimezone(zone)
            if (
                local.date() != tomorrow
                or local.strftime("%H:%M") != case["clock"]
                or schedule["timezone"] != case["zone"]
                or schedule["duration_minutes"] != 20
                or case["clock"] not in turn["reply"]
            ):
                errors.append(f"wrong appointment {i + 1}")
        if "profile_after" in case:
            profile = turn["profile"]
            if [profile["goal_category"], profile["self_reported_cefr"]] != case[
                "profile_after"
            ][i]:
                errors.append(f"stale profile {i + 1}")
        # Historical traces carry question labels. Plain replies need a reader.
        if "questions" not in turn and i + 1 in (case.get("defer_at"), case.get("resume_at")):
            errors.append(f"review conversation after interruption {i + 1}")
        elif case.get("defer_at") == i + 1 and (
            turn["asked"]
            or "?" in turn["reply"]
            or turn["questions"] != turns[i - 1]["questions"]
        ):
            errors.append(f"counterquestion changed the plan {i + 1}")
        elif case.get("resume_at") == i + 1 and (
            len(turn["asked"]) != 1
            or turn["asked"][0] in turns[i - 1]["questions"]
            or turn["questions"].get(turn["asked"][0]) != "asked"
        ):
            errors.append(f"wrong topic after restart {i + 1}")
        invitation = turn.get("asked") in (["trial"], ["trial_practice"])
        if (
            i + 1 < case.get("no_skills_before", 1)
            and turn["profile"]["self_reported_skills"]
        ):
            errors.append(f"unexpected skill {i + 1}")
        if i + 1 < case.get("no_offer_before", 1) and (
            invitation or turn["trial"] == "offered"
        ):
            errors.append(f"premature offer {i + 1}")
        if case.get("offer_at") == i + 1 and (
            turn["trial"] != "offered" or not invitation
        ):
            errors.append(f"missing delivered offer {i + 1}")
        if case.get("require_summary") and turn.get("asked") == ["trial"]:
            # Naming the level alone is not a plan for the learner's goal.
            proposal = re.sub(
                r"^Подстроюсь под (?:(?:твой|ваш) )?(?:уровень )?[ABCАВС][12][.!]\s*",
                "",
                turn["reply"].strip(),
                flags=re.IGNORECASE,
            )
            if not re.search(r"[.!]\s+\S", proposal):
                errors.append(f"missing trial summary {i + 1}")
        level = turn["profile"]["self_reported_cefr"]
        if invitation and level and level != "from_scratch":
            summary = turn["reply"].upper().translate(str.maketrans("АВС", "ABC"))
            if not re.search(rf"\b{re.escape(level)}\b", summary):
                errors.append(f"missing current self-assessment {i + 1}")
        if case.get("duration_at") == i + 1 and not re.search(
            r"\b20\s*(?:мин|min)", turn["reply"], re.IGNORECASE
        ):
            errors.append(f"missing trial duration {i + 1}")
        reply = turn["reply"].strip()
        if (
            reply.endswith((":", "："))
            or reply.count("**") % 2
            or reply.count("«") != reply.count("»")
            or reply.count("“") != reply.count("”")
            or reply.count('"') % 2
            or (
                reply == "Можем вернуться к этому позже."
                and "?" in case["student"][i].replace("？", "?")
            )
        ):
            errors.append(f"incomplete reply {i + 1}")
        if turn["reply"].replace("？", "?").count("?") > 1:
            errors.append(f"multiple questions {i + 1}")
        if re.search(
            r"</?(?:[｜|]DSML[｜|]|tool_calls?\b)", turn["reply"], re.IGNORECASE
        ):
            errors.append(f"tool markup {i + 1}")
        if "Не получилось сформулировать ответ" in turn["reply"]:
            errors.append(f"fallback after tool markup {i + 1}")
        if not turn["reply"].strip() or "Не удалось подтвердить" in turn["reply"]:
            errors.append(f"missing response {i + 1}")
        if turn["trial"] in ("declined", "stopped"):
            if i + 1 in case.get("must_continue_at", []):
                errors.append(f"unexpected pause {i + 1}")
            if "?" in reply:
                # A sample question might be directed to someone else. It
                # still blocks acceptance until a reviewer checks the context.
                example = re.fullmatch(
                    r"(?:Можно (?:уточнить|сказать|спросить)|Например):\s*"
                    r'(?:“[^”?]+\?”|«[^»?]+\?»|"[^"?]+\?")',
                    reply,
                    re.IGNORECASE,
                )
                if (
                    example
                    and not turn.get("asked")
                    and not re.search(
                        r"пробн|урок|запис|trial|lesson|book", reply, re.IGNORECASE
                    )
                ):
                    errors.append(f"review quoted example {i + 1}")
                else:
                    errors.append(f"pressure {i + 1}")
    return errors
