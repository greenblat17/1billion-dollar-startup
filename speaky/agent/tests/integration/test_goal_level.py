import json

import psycopg
import pytest

from .test_onboarding import Dialogue, application, send
from .test_profile import ProfileAPI, facts

pytestmark = pytest.mark.usefixtures("text_env", "db")


@pytest.mark.parametrize("method", ["save_goal", "record_goal_only", "record_both"])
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
    if method != "save_goal":
        dialogue.reports[change] = {"category": "work", "goal_quote": "для работы"}
        if method == "record_both":
            dialogue.reports[change]["level"] = "B1"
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
    calls = [
        call["function"]
        for message in dialogue.requests[-1]["messages"]
        for call in message.get("tool_calls", [])
    ]
    assert len(calls) == 2
    assert calls[-1]["name"] == (
        "save_goal" if method == "save_goal" else "record_profile"
    )
    arguments = json.loads(calls[-1]["arguments"])
    assert arguments == dialogue.reports.get(change, {"category": "work"})
