import json

import psycopg
import pytest

from .onboarding import Dialogue, ProfileAPI, application, facts, send

pytestmark = pytest.mark.usefixtures("text_env", "db")


def test_combined_answer_and_retry(db: psycopg.Connection) -> None:
    text = "Для работы, у меня A2, понимаю хорошо, говорить трудно"
    skills = [
        {
            "skill": "listening",
            "assessment": "strength",
            "description": "понимаю хорошо",
        },
        {
            "skill": "speaking",
            "assessment": "weakness",
            "description": "говорить трудно",
        },
    ]
    dialogue = Dialogue(
        reports={text: {"category": "work", "level": "A2", "skills": skills}}
    )
    core = ProfileAPI("before")
    with application(core, dialogue) as api:
        send(api, "1", text)
        send(api, "1", text)
    assert core.calls == [
        "register",
        "write",
        "patch",
        "lookup_profile",
        "lookup_profile",
        "renew",
        "patch",
        "release",
    ]
    first, retry = core.patches
    assert (
        first["operation_id"] == retry["operation_id"] != core.writes[0]["operation_id"]
    )
    assert (
        first["changes"]
        == retry["changes"]
        == {"self_reported_cefr": "A2", "self_reported_skills": skills}
    )
    assert db.execute(
        "SELECT profile_operation_id::text,profile_changes,profile_outcome FROM agent.text_turns"
    ).fetchone() == (first["operation_id"], first["changes"], "confirmed")
    assert facts(dialogue)["goal_category"] == "work"
    assert facts(dialogue)["self_reported_skills"] == skills
    assert not dialogue.requests[-1].get("tools")


def test_gradual_profile_survives_restart_and_retraction() -> None:
    grammar = [
        {"skill": "grammar", "assessment": "strength", "description": "Правила знаю"},
        {
            "skill": "grammar",
            "assessment": "weakness",
            "description": "применять трудно",
        },
    ]
    vocabulary = {
        "skill": "vocabulary",
        "assessment": "weakness",
        "description": "слова забываю",
    }
    dialogue = Dialogue(
        reports={
            "Учил в школе, A2, читать легко": {
                "experience": "Учил в школе",
                "level": "A2",
            },
            "Правила знаю, применять трудно": {"skills": grammar},
            "слова забываю": {"skills": [vocabulary]},
            "Снимаю свою оценку": {"level": "retract"},
        }
    )
    core = ProfileAPI()
    with application(core, dialogue) as api:
        send(api, "1", "Учил в школе, A2, читать легко")
        send(api, "2", "Правила знаю, применять трудно")
    with application(core, dialogue) as api:
        send(api, "3", "слова забываю")
        send(api, "4", "Снимаю свою оценку")
        send(api, "5", "/start")
    assert [p["changes"] for p in core.patches] == [
        {"experience": "Учил в школе", "self_reported_cefr": "A2"},
        {"self_reported_skills": grammar},
        {"self_reported_skills": [*grammar, vocabulary]},
        {"self_reported_cefr": None},
    ]
    assert not core.writes
    assert facts(dialogue)["self_reported_skills"] == [*grammar, vocabulary]
    assert facts(dialogue)["experience"] == "Учил в школе"
    assert facts(dialogue)["self_reported_cefr"] is None


def test_lookup_after_restart_uses_fresh_profile() -> None:
    core = ProfileAPI("unavailable")
    dialogue = Dialogue(reports={"у меня A2": {"level": "A2"}})
    with application(core, dialogue) as api:
        assert "Не удалось подтвердить" in send(api, "1", "у меня A2")
    with application(core, dialogue) as api:
        send(api, "2", "/start", status=503)
        assert len(dialogue.requests) == 2
        core.profile_fault = ""
        core.profile["self_reported_cefr"] = "C2"
        send(api, "3", "/start")
    assert len(core.patches) == 1
    assert facts(dialogue)["self_reported_cefr"] == "C2"
    history = dialogue.requests[-1]["messages"]
    (call,) = [m for m in history if m.get("tool_calls")]
    (result,) = [m for m in history if m["role"] == "tool"]
    assert call == dialogue.requests[1]["messages"][-2]
    assert call["tool_calls"][0]["id"] == result["tool_call_id"] == "call-1"
    assert json.loads(result["content"]) == dict(
        success=True,
        code="SAVED",
        data=dict(goal=None, profile_fields=["self_reported_cefr"], trial="intro"),
    )
    assert [m.get("content") for m in dialogue.requests[-1]["messages"]].count(
        "у меня A2"
    ) == 1


def test_level_correction_cannot_reuse_old_goal_as_new_evidence() -> None:
    core = ProfileAPI()
    dialogue = Dialogue(
        {"для поездок": "travel"},
        reports={
            "Вообще-то у меня B1": {
                "level": "B1",
            }
        },
    )
    with application(core, dialogue) as api:
        send(api, "1", "для поездок")
        send(api, "2", "Вообще-то у меня B1")
    assert len(core.writes) == 1
    assert facts(dialogue)["goal"] == "для поездок"
    assert facts(dialogue)["self_reported_cefr"] == "B1"
