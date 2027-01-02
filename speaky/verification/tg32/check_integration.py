"""Reconcile saved TG-32 evidence with the approved conversation. No API calls."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
EVIDENCE = ROOT / "evidence"


def read(path):
    return json.loads(path.read_text())


def recorded(name, case):
    rows = (json.loads(line) for line in (EVIDENCE / name).read_text().splitlines())
    turns = [row for row in rows if row["case"] == case]
    assert turns[0]["input"] == "/start"
    assert turns[0]["reply"].startswith("Привет! Я Саша")
    assert len({row["student"] for row in turns}) == 1
    for row in turns:
        assert len(row["message_ids"]) == 1
        calls = row["calls"]
        if row["input"] == "/start":
            assert [call["kind"] for call in calls] == ["reply"]
        else:
            assert calls[0]["kind"] == "extraction"
        if calls[-1]["kind"] == "reply":
            assert calls[-1]["output"] == row["reply"]
            assert not row["lesson"]
    return turns


def telegram(name="telegram-family.json"):
    original = read(ROOT / "contrast/family-trial.json")["messages"]
    fixture = read(ROOT.parent / "telegram/family.json")
    report = read(EVIDENCE / name)
    assert report["status"] == "PASS" and report["cleanup"] == "verified"
    messages = report["telegram"]
    history = report["history"]
    assert len(history) == len(messages) == 5
    for index in range(3):
        expected = original[index * 2]["content"]
        assert fixture[index]["reply"] == messages[index]["text"] == expected
    for turn, message in zip(history, messages, strict=True):
        assert turn["assistant"] == message["text"]
        assert turn["outcome"] == turn["agent_outcome"] == "accepted"
        assert turn["receipt_status"] == "confirmed"
        assert turn["delivery_id"] == turn["agent_delivery_id"]
    if name == "structured-delivery.json":
        assert [item["question_topic"] for item in history] == [
            "other",
            "weakness",
            "trial",
            "schedule",
            None,
        ]
    assert history[2]["asked_topics"] == ["trial"]
    assert history[3]["student"] == "да" and history[3]["trial_decision"] == "consented"
    assert not any(t["trial_outcome"] or t["workflow_completed_at"] for t in history[:-1])
    final = history[-1]
    assert final["trial_outcome"] == "confirmed" and final["workflow_completed_at"]
    (lesson,) = report["lessons"]
    assert lesson["id"] == final["trial_lesson_id"]
    assert lesson["student_id"] == final["student_id"]
    zone = ZoneInfo("Europe/Moscow")
    stamp = final["received_at"]
    fmt = "%Y-%m-%dT%H:%M:%S.%f%z" if "." in stamp else "%Y-%m-%dT%H:%M:%S%z"
    tomorrow = datetime.strptime(stamp, fmt).astimezone(zone) + timedelta(days=1)
    assert datetime.fromisoformat(lesson["starts_at"]) == tomorrow.replace(
        hour=19, minute=0, second=0, microsecond=0
    )
    assert lesson["duration_minutes"] == 20 and lesson["status"] == "scheduled"
    assert tomorrow.strftime("%d.%m.%Y в 19:00 (Europe/Moscow)") in final["assistant"]
    print("Approved text, five receipts and one matching scheduled lesson verified")


def check_booking(turns):
    assert not any(turn["lesson"] for turn in turns[:-1])
    assert turns[-1]["trial"] == "consented"
    assert turns[-1]["booking"]["status"] == "scheduled"
    schedule = turns[-1]["booking"]["schedule"]
    assert schedule["duration_minutes"] == 20 and schedule["timezone"] == "Europe/Moscow"
    local = datetime.fromisoformat(schedule["starts_at"]).astimezone(ZoneInfo(schedule["timezone"]))
    assert local.strftime("%H:%M") == "19:00"
    assert local.strftime("%d.%m.%Y в %H:%M") in turns[-1]["reply"]


def live():
    for run in ("live.jsonl", "repeat.jsonl"):
        turns = recorded(run, "family")
        assert turns[2]["asked"] == ["trial"] and turns[2]["trial"] == "offered"
        assert turns[3]["input"] == "да" and turns[3]["trial"] == "consented"
        assert "когда" in turns[3]["reply"].lower()
        profile = turns[-1]["profile"]
        assert profile["goal_category"] == "everyday" and profile["self_reported_cefr"] == "A2"
        check_booking(turns)
    direct = recorded("direct.jsonl", "direct")
    assert direct[1]["trial"] == "consented" and direct[1]["profile"]["goal_category"] == "work"
    assert "утра" in direct[2]["reply"] and "вечера" in direct[2]["reply"]
    check_booking(direct)
    clarification = recorded("clarification.jsonl", "correction")
    assert not clarification[-1]["calls"][-1]["usage"].get("replayed")
    correction = recorded("second-yes.jsonl", "correction")
    assert correction[-2]["reply"] == clarification[-1]["reply"]
    assert correction[-2]["calls"][-1]["usage"]["replayed"]
    assert not correction[-1]["calls"][-1]["usage"].get("replayed")
    assert [row["profile"]["goal_category"] for row in correction[1:3]] == ["work", "travel"]
    assert correction[-1]["profile"]["self_reported_cefr"] == "B1"
    assert [row["input"] for row in correction[-2:]] == ["да", "да"]
    assert not correction[-3]["asked"] and correction[-2]["asked"] == ["trial"]
    assert [row["trial"] for row in correction[-2:]] == ["offered", "consented"]
    assert not any(row["lesson"] for row in correction)
    for row in recorded("live.jsonl", "refusal")[-2:]:
        assert row["trial"] == "declined" and not row["lesson"] and "?" not in row["reply"]
    limits = recorded("live.jsonl", "limits")
    assert limits[-1]["profile"]["goal"] == limits[1]["profile"]["goal"]
    assert not limits[-1]["profile"]["level"] and not limits[-1]["lesson"]
    print(
        "Two family bookings, direct request, profile correction, two distinct yeses, pause and limits verified"
    )


def structured():
    groups = {}
    students = set()
    for name in ("structured-clock.jsonl", "structured-controls.jsonl"):
        for line in (EVIDENCE / name).read_text().splitlines():
            row = json.loads(line)
            assert row["model"] == "gpt-6.2-sol"
            assert len(row["message_ids"]) == 1
            turns = groups.setdefault(row["case"], [])
            if not turns:
                assert row["student"] not in students and row["input"] == "/start"
                students.add(row["student"])
            else:
                assert row["student"] == turns[0]["student"]
            calls = row["calls"]
            assert not any(call["usage"].get("replayed") for call in calls)
            kinds = [] if row["input"] == "/start" else ["extraction", "verification"]
            if not row["lesson"]:
                kinds.extend(["reply", "inspection"])
                assert calls[-2]["output"] == row["reply"]
                check = json.loads(calls[-1]["output"])
                assert check["safe"]
                if check["topic"] != "none":
                    assert check["quote"] and check["quote"] in row["reply"]
            assert [call["kind"] for call in calls] == kinds
            turns.append(row)
    clock = groups["clock"]
    assert [turn["input"] for turn in clock[2:]] == [
        "да давай",
        "а прямо сейчас можно?",
        "18 00 мск",
        "да",
    ]
    assert clock[1]["asked"] == ["trial"] and clock[1]["trial"] == "offered"
    assert all(row["trial"] == "consented" for row in clock[2:])
    assert not any(row["lesson"] for row in clock[:-1])
    assert json.loads(clock[3]["calls"][1]["output"])["act"] == "now"
    proposal = json.loads(clock[4]["calls"][-1]["output"])
    assert proposal["topic"] == "confirm_time"
    assert json.loads(clock[5]["calls"][0]["output"])["confirm_time_quote"] == "да"
    assert json.loads(clock[5]["calls"][1]["output"])["time"] == "confirm"
    booking = clock[-1]["booking"]
    assert booking["status"] == "scheduled"
    schedule = booking["schedule"]
    assert schedule["duration_minutes"] == 20
    assert schedule["timezone"] == proposal["proposed_zone"] == "Europe/Moscow"
    instant = datetime.fromisoformat(schedule["starts_at"])
    assert instant == datetime.fromisoformat(proposal["proposed_at"])
    assert (
        instant.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y в %H:%M")
        == "31.12.2026 в 18:00"
    )
    assert "31.12.2026 в 18:00 (Europe/Moscow)" in clock[-1]["reply"]
    other = groups["format"]
    assert other[-1]["input"] == "да"
    assert json.loads(other[-2]["calls"][-1]["output"])["topic"] == "other"
    assert not any(row["lesson"] or row["trial"] == "consented" for row in other)
    assert all(row["trial"] == "declined" and not row["lesson"] for row in groups["refusal"][-2:])
    direct = groups["direct"]
    assert direct[1]["trial"] == "consented"
    assert "утра" in direct[2]["reply"] and "вечера" in direct[2]["reply"]
    check_booking(direct)

    for filename in ("structured-clock.txt", "structured-pinned-sol.txt"):
        log = (EVIDENCE / filename).read_text().splitlines()
        turns = [json.loads(line) for line in log if line.startswith('{"input":')]
        assert len(turns) == 6 and turns[0]["asked"] == ["trial"]
        assert "заранее) Давай попробуем пообщаться на пробном уроке?" in turns[0]["reply"]
        assert [turn["input"] for turn in turns[1:]] == [
            "да давай",
            "А сейчас?",
            "18 00 мск",
            "да",
            "да",
        ]
        assert turns[0]["trial"] == "offered" and all(
            row["trial"] == "consented" for row in turns[1:]
        )
        assert not any(row["lesson"] for row in turns[:4])
        assert len({row["message_ids"][0] for row in turns}) == 6
        assert turns[4]["booking"] == turns[5]["booking"]
        assert turns[4]["booking"]["lesson_id"] in log[-1]
        assert "02.01.2030 в 18:00 (Europe/Moscow)" in turns[4]["reply"]
        assert log[-1].startswith(
            "PASS one Core lesson, one operation, six accepted messages, one completion"
        )
    print(
        "Structured questions, confirmed dates, negative controls and repeated confirmation verified"
    )


def multipart():
    report = read(EVIDENCE / "multipart-telegram.json")
    assert report["status"] == "PASS" and report["cleanup"] == "verified"
    history = report["history"]
    assert [(h["update_id"], h["position_index"]) for h in history] == [
        (1, 0), (2, 0), (3, 0), (3, 1), (4, 0), (5, 0)
    ]
    assert history[2]["agent_turn_id"] == history[3]["agent_turn_id"]
    assert [h["question_topic"] for h in history[2:4]] == [None, "trial"]
    assert history[4]["trial_decision"] == "consented"
    assert len({h["message_id"] for h in history}) == len({h["delivery_id"] for h in history}) == 6
    for row, sent in zip(history, report["telegram"], strict=True):
        assert row["assistant"] == sent["text"]
        assert row["agent_external_id"] == row["external_id"] == str(sent["message_id"])
        assert row["receipt_status"] == "confirmed" and row["agent_outcome"] == "accepted"
    (lesson,) = report["lessons"]
    assert lesson["id"] == history[-1]["trial_lesson_id"]
    assert [h["message_id"] for h in history if h["workflow_completed_at"]] == [history[-1]["message_id"]]

    cases = {}
    seen = set()
    for line in (EVIDENCE / "multipart-sol.jsonl").read_text().splitlines():
        row = json.loads(line)
        turns = cases.setdefault(row["case"], [])
        calls = row["calls"]
        assert row["model"] == "gpt-6.2-sol" and not any(c["usage"].get("replayed") for c in calls)
        expected = ["extraction", "verification"] if turns else []
        ids, parts = row["message_ids"], row["messages"]
        assert parts and all(text.strip() for text in parts)
        assert len(set(ids)) == len(ids) == len(parts) and seen.isdisjoint(ids)
        seen.update(ids)
        if row["lesson"]:
            assert ids == [row["final_message_id"]]
        else:
            assert row["final_message_id"] is None
            expected.extend(["reply", "inspection"])
            assert calls[-2]["output"] == "\n\n".join(parts)
            check = json.loads(calls[-1]["output"])
            assert check["safe"] and check["quote"]
            assert [check["topic"] if check["quote"] in text else None for text in parts] == row["question_topics"]
        assert [c["kind"] for c in calls] == expected
        turns.append(row)
    family, clock = cases["family"], cases["clock"]
    assert len(family[1]["messages"]) == 1
    assert family[2]["question_topics"] == [None, "trial"] and family[3]["trial"] == "consented"
    check_booking(family)
    assert clock[1]["question_topics"] == ["trial", None] and clock[2]["trial"] == "consented"
    assert clock[-2]["question_topics"] == ["confirm_time"] and clock[-1]["input"] == "да"
    assert not any(t["lesson"] for t in clock[:-1])
    proposal = json.loads(clock[-2]["calls"][-1]["output"])
    schedule = clock[-1]["booking"]["schedule"]
    assert datetime.fromisoformat(schedule["starts_at"]) == datetime.fromisoformat(proposal["proposed_at"])
    assert schedule["timezone"] == proposal["proposed_zone"]
    print("Multipart delivery, Sol drafts, consent and both scheduled lessons verified")


if __name__ == "__main__":
    telegram()
    live()
    telegram("structured-delivery.json")
    structured()
    multipart()
