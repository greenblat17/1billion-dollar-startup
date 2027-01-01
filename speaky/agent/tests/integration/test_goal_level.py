import json

import psycopg
import pytest

from .onboarding import Dialogue, ProfileAPI, application, facts, send

pytestmark = pytest.mark.usefixtures("text_env", "db")


def test_goal_correction_retains_the_explicit_level_after_restart(
    db: psycopg.Connection,
) -> None:
    initial = "Для учёбы, у меня A2."
    change = "На самом деле для работы, я B1."
    core = ProfileAPI()
    core.correction = change
    dialogue = Dialogue(
        {change: "work"},
        reports={initial: {"category": "study", "level": "A2"}},
    )
    dialogue.reports[change] = {
        "category": "work",
        "level": "B1",
    }
    with application(core, dialogue) as api:
        send(api, "1", initial)
        assert facts(dialogue)["self_reported_cefr"] == "A2"
        send(api, "2", change)
        send(api, "2", change)
    with application(core, dialogue) as api:
        send(api, "3", "/start")
    assert facts(dialogue)["goal_category"] == "work"
    assert facts(dialogue)["self_reported_cefr"] == "B1"
    assert [patch["changes"] for patch in core.patches] == [
        {"self_reported_cefr": "A2"},
        {"self_reported_cefr": "B1"},
    ]
    assert len(core.writes) == 2
    assert core.calls == ["register", "write", "patch", "release"] * 2
    assert db.execute(
        "SELECT goal_outcome,profile_outcome,id<>profile_operation_id FROM agent.text_turns WHERE request_id='2'"
    ).fetchone() == ("confirmed", "confirmed", True)
    history = dialogue.requests[-1]["messages"]
    first = dialogue.requests[1]["messages"][-2:]
    second = dialogue.requests[3]["messages"][-2:]
    assert dialogue.requests[2]["messages"][2:4] == first
    assert [m for m in history if m["role"] == "tool" or m.get("tool_calls")] == [
        *first,
        *second,
    ]
    for call, output in (first, second):
        assert call["tool_calls"][0]["function"]["name"] == "save_goal"
        assert json.loads(output["content"])["data"]["profile_fields"] == [
            "self_reported_cefr"
        ]
    assert [m["content"] for m in history if m["role"] == "user"] == [
        initial,
        change,
        "/start",
    ]
    rows = db.execute(
        "SELECT profile_arguments FROM agent.text_turns WHERE profile_call_id IS NOT NULL ORDER BY request_id"
    ).fetchall()
    assert len(rows) == 2
    assert json.loads(rows[-1][0]) == dialogue.reports[change]


@pytest.mark.parametrize("text", ["b1.", "B1.", "в1!", "примерно би один"])
@pytest.mark.parametrize("after_experience", [True, False])
def test_standalone_level_after_either_question_requires_extraction(
    text: str,
    after_experience: bool,
) -> None:
    core = ProfileAPI()
    dialogue = Dialogue(
        {"Для работы.": "work"},
        reports={text: {"level": "B1"}},
    )
    with application(core, dialogue) as api:
        send(api, "1", "Для работы.")
        assert facts(dialogue)["step"] == "intro"
        if after_experience:
            send(api, "1b", "/start")
            assert facts(dialogue)["step"] == "intro"
        dialogue.replies[text] = "Что пока сложно?"
        assert send(api, "2", text) == "Что пока сложно?"
        request, response = dialogue.requests[-2:]
        assert {t["function"]["name"] for t in request["tools"]} == {
            "save_goal",
            "record_profile",
        }
        assert not response.get("tools") and not response.get("tool_choice")
        assert facts(dialogue)["self_reported_cefr"] == "B1"
        assert facts(dialogue)["step"] == "intro"
    assert [patch["changes"] for patch in core.patches] == [
        {"self_reported_cefr": "B1"}
    ]


@pytest.mark.parametrize(
    "text",
    ["B1?", "Хочу B1", "B1 или A2", "Не B1", "A2 в июне", "Хочу С1", "У друга В1"],
)
def test_do_not_store_a_level_for_an_uncertain_answer(text: str) -> None:
    core = ProfileAPI()
    dialogue = Dialogue({"Для работы.": "work"})
    with application(core, dialogue) as api:
        send(api, "1", "Для работы.")
        send(api, "2", text)
    assert dialogue.requests[-1].get("tool_choice") in (None, "auto")
    assert core.patches == []


def test_direct_reply_without_a_level_call_cannot_advance() -> None:
    core = ProfileAPI()
    dialogue = Dialogue({"Для работы.": "work"})
    dialogue.replies["B1."] = "Можно не спешить."
    with application(core, dialogue) as api:
        send(api, "1", "Для работы.")
        assert send(api, "2", "B1.") == "Можно не спешить."
        assert len(dialogue.requests) == 3
        send(api, "3", "/start")
        assert facts(dialogue)["self_reported_cefr"] is None
    assert core.patches == []
