import json

import psycopg
import pytest

from .test_onboarding import Dialogue, application, send
from .test_profile import ProfileAPI, facts

pytestmark = pytest.mark.usefixtures("text_env", "db")


@pytest.mark.parametrize("method", ["full_quote", "record_goal_only", "record_both"])
def test_goal_correction_retains_the_explicit_level_after_restart(
    db: psycopg.Connection, method: str
) -> None:
    initial = "Для учёбы, у меня A2."
    change = "На самом деле для работы, я B1."
    core = ProfileAPI()
    core.correction = change
    dialogue = Dialogue(
        {change: "work"},
        reports={
            initial: {"category": "study", "level": "A2", "goal_quote": "Для учёбы"}
        },
    )
    if method != "full_quote":
        dialogue.reports[change] = {"category": "work", "goal_quote": "для работы"}
        if method == "record_both":
            dialogue.reports[change]["level"] = "B1"
    dialogue.readings[change] = {"level": "B1", "level_quote": "B1"}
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
    assert all(m["role"] != "tool" and not m.get("tool_calls") for m in history)
    assert [m["content"] for m in history if m["role"] == "user"] == [
        initial,
        change,
        "/start",
    ]
    rows = db.execute(
        "SELECT profile_arguments FROM agent.text_turns WHERE profile_call_id IS NOT NULL ORDER BY request_id"
    ).fetchall()
    assert len(rows) == 2
    assert json.loads(rows[-1][0]) == dialogue.reports.get(
        change, {"category": "work", "goal_quote": change}
    )


@pytest.mark.parametrize(
    ("text", "level"), [("B1.", None), ("B1.", "B1"), ("в1!", None)]
)
@pytest.mark.parametrize("after_experience", [True, False])
def test_standalone_level_after_either_question_requires_extraction(
    text: str,
    level: str | None,
    after_experience: bool,
) -> None:
    core = ProfileAPI()
    dialogue = Dialogue(
        {"Для работы.": "work"},
        reports={text: {"level": level}},
    )
    dialogue.readings[text] = {"level": "B1", "level_quote": text[:2]}
    with application(core, dialogue) as api:
        send(api, "1", "Для работы.")
        assert facts(dialogue)["step"] == "level"
        if after_experience:
            send(api, "1b", "/start")
            assert facts(dialogue)["step"] == "experience"
        assert send(api, "2", text) == "Что пока сложно?"
        request, response = dialogue.requests[-2:]
        assert request["response_format"] == {"type": "json_object"}
        assert not request.get("tools")
        assert not response.get("tools") and not response.get("tool_choice")
        assert facts(dialogue)["self_reported_cefr"] == "B1"
        assert facts(dialogue)["step"] == "weakness"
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


def test_provider_ignoring_the_required_level_call_cannot_advance() -> None:
    core = ProfileAPI()
    dialogue = Dialogue({"Для работы.": "work"})
    dialogue.readings["B1."] = {"level": "B1", "level_quote": "B1"}
    with application(core, dialogue) as api:
        send(api, "1", "Для работы.")
        assert "Не удалось подтвердить" in send(api, "2", "B1.")
        send(api, "3", "/start")
        assert facts(dialogue)["questions"] == {"level": "asked"}
    assert core.patches == []
