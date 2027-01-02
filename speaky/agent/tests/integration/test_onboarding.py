import json
from dataclasses import replace

import psycopg
import pytest

from speaky_agent.domain.history import ToolCall, ToolExchange
from speaky_agent.domain.onboarding import ProfileAnswer, Stage
from speaky_agent.dto.onboarding import AppliedFacts, OnboardingInput
from speaky_agent.runtimes.livekit.dto.onboarding import Facts
from speaky_agent.services.tools.onboarding import DialogueState

from .onboarding import (
    CLARIFY,
    EXPERIENCE,
    GOAL,
    GREETING,
    LEVEL,
    Dialogue,
    StudentAPI,
    application,
    send,
)


@pytest.mark.usefixtures("text_env")
@pytest.mark.parametrize("fault", ["after", "before"])
def test_goal_dialogue(db: psycopg.Connection, fault: str) -> None:
    core, dialogue = StudentAPI(fault), Dialogue()
    with application(core, dialogue) as api:
        assert send(api, "1", "/start") == GREETING
        if fault == "after":
            assert send(api, "2", "Надо подтянуть английский") == CLARIFY
        assert not core.calls
        assert send(api, "3", GOAL) == LEVEL
        assert send(api, "3", GOAL) == LEVEL
        dialogue.replies["/start"] = EXPERIENCE
        assert send(api, "4", "/start") == EXPERIENCE
    expected = ["register", "write", "lookup"]
    if fault == "before":
        expected.extend(["renew", "write"])
    assert core.calls == [*expected, "release"]
    key = core.writes[0]["operation_id"]
    assert {write["operation_id"] for write in core.writes} == {key}
    assert core.result["goal"] == {
        "goal_id": "g1",
        "category_id": "work",
        "original_text": GOAL,
    }
    assert (
        db.execute("""SELECT onboarding_version,goal_event::text,goal_category,goal_text
        FROM agent.conversations JOIN agent.text_turns USING(student_id) WHERE request_id='3'""").fetchone()
        == (1, key, "work", GOAL)
    )
    greeting, *intermediate, clear, resumed, repeat = dialogue.requests
    assert "AI-репетитор" in greeting["messages"][0]["content"] and not greeting.get(
        "tools"
    )
    if fault == "after":
        assert "если цель неясна" in intermediate[0]["messages"][0]["content"].lower()
        assert CLARIFY in [m.get("content") for m in repeat["messages"]]
    assert {t["function"]["name"] for t in clear["tools"]} == {
        "save_goal",
        "record_profile",
    }
    assert "save_goal" in clear["messages"][0]["content"]
    assert set(
        Facts.model_json_schema()["properties"]["category"]["anyOf"][0]["enum"]
    ) == {"work", "study", "travel", "exams", "relocation", "everyday", "other"}
    assert resumed["messages"][-3] == {"role": "user", "content": GOAL}
    call, result = resumed["messages"][-2:]
    assert call["tool_calls"][0]["function"]["name"] == "save_goal"
    assert result["role"] == "tool" and json.loads(result["content"])["success"] is True
    assert GOAL in resumed["messages"][0]["content"]
    following = repeat["messages"]
    assert following[-5:] == [
        {"role": "user", "content": GOAL},
        call,
        result,
        {"role": "assistant", "content": LEVEL},
        {"role": "user", "content": "/start"},
    ]
    assert [m for m in following if m["role"] == "system"] == [following[0]]
    assert "goal_quote" not in json.dumps(following)
    assert not resumed.get("tools") and not repeat.get("tools")
    assert GOAL in repeat["messages"][0]["content"]
    assert GREETING in [m.get("content") for m in repeat["messages"]]


@pytest.mark.usefixtures("text_env")
@pytest.mark.parametrize("fault", ["register", "write"])
def test_unconfirmed_goal(db: psycopg.Connection, fault: str) -> None:
    core, dialogue = StudentAPI(fault), Dialogue()
    with application(core, dialogue) as api:
        assert "Не удалось подтвердить" in send(api, "1", GOAL)
    assert core.calls == (
        ["register", "release"]
        if fault == "register"
        else ["register", "write", "release"]
    )
    assert not core.result and len(dialogue.requests) == 2
    assert (
        json.loads(dialogue.requests[-1]["messages"][-1]["content"])["code"]
        == "UNKNOWN"
    )
    assert db.execute(
        "SELECT onboarding_version FROM agent.conversations"
    ).fetchone() == (0,)


@pytest.mark.usefixtures("text_env")
def test_stale_step_stops_until_recovery(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, dialogue = StudentAPI(), Dialogue()
    stale_action_denied = False
    apply = DialogueState.apply

    async def interrupt(
        tool: DialogueState, facts: OnboardingInput, call: ToolCall
    ) -> AppliedFacts:
        result = await apply(tool, facts, call)
        nonlocal stale_action_denied
        assert db.execute(
            "SELECT onboarding_version FROM agent.conversations"
        ).fetchone() == (1,)
        with pytest.raises(RuntimeError, match="Stale goal write"):
            await tool.workflow.save(
                "travel",
                "stale",
                ToolExchange(
                    ToolCall("save_goal", "stale-call", '{"category":"travel"}'),
                    result.output,
                ),
                ProfileAnswer({}, None, {}),
            )
        stale_action_denied = True
        return replace(result, stage=Stage.ASK_GOAL)

    with application(core, dialogue) as api:
        with monkeypatch.context() as patch:
            patch.setattr(DialogueState, "apply", interrupt)
            send(api, "1", GOAL, status=500)
        assert stale_action_denied
        assert len(dialogue.requests) == 1
        assert core.calls == ["register", "write", "release"]
        assert send(api, "2", "/start") == LEVEL
    assert len(dialogue.requests) == 2 and not dialogue.requests[-1].get("tools")
    assert GOAL in dialogue.requests[-1]["messages"][0]["content"]
    assert len(core.writes) == 1


@pytest.mark.usefixtures("text_env", "db")
@pytest.mark.parametrize(
    ("answer", "category"), [("просто в жизни", "everyday"), ("на созвонах", "work")]
)
def test_skill_needs_a_situation(answer: str, category: str) -> None:
    core, dialogue = StudentAPI(), Dialogue({answer: category})
    skill = "хочу свободн говорить"
    with application(core, dialogue) as api:
        assert send(api, "1", skill) == CLARIFY
        assert not core.calls
        send(api, "2", answer)

    first, clarification, resumed = dialogue.requests
    assert first.get("tools") and not first.get("response_format")
    instructions = first["messages"][0]["content"]
    assert "в каких ситуациях" in instructions and "не угадывай" in instructions
    assert [m["content"] for m in clarification["messages"][1:]] == [
        skill,
        CLARIFY,
        answer,
    ]
    assert core.calls == ["register", "write", "release"]
    assert core.result["goal"] == {
        "goal_id": "g1",
        "category_id": category,
        "original_text": answer,
    }
    assert answer in resumed["messages"][0]["content"] and not resumed.get("tools")


@pytest.mark.usefixtures("text_env")
@pytest.mark.parametrize("category", ["travel", "work"])
def test_correct_goal_and_resume(db: psycopg.Connection, category: str) -> None:
    original = "для поездок"
    correction = (
        "вообще-то для работы" if category == "work" else "для поездок по Европе"
    )
    core = StudentAPI(correction=correction)
    dialogue = Dialogue({original: "travel", correction: category})
    with application(core, dialogue) as api:
        send(api, "1", original, acknowledge=False)
        assert core.result["goal"]["original_text"] == original
        assert core.result["goal"]["category_id"] == "travel"
        send(api, "2", correction)
        assert core.result["goal"] == {
            "goal_id": "g1",
            "category_id": category,
            "original_text": correction,
        }
    with application(core, dialogue) as api:
        send(api, "3", "/start")

    assert core.calls == ["register", "write", "release"] * 2
    first, second = core.writes
    assert first["operation_id"] != second["operation_id"]
    assert db.execute(
        "SELECT goal_event::text FROM agent.conversations"
    ).fetchall() == [(second["operation_id"],)]
    _, _, change, resumed, restart = dialogue.requests
    assert {t["function"]["name"] for t in change["tools"]} == {
        "save_goal",
        "record_profile",
    }
    assert LEVEL not in [m.get("content") for m in change["messages"]]
    assert "даже если категория не меняется" in change["messages"][0]["content"]
    for request in resumed, restart:
        assert not request.get("tools")
        facts = request["messages"][0]["content"]
        assert correction in facts and category in facts
    history = restart["messages"][1:]
    assert [m.get("content") for m in history].count(LEVEL) == 1
    assert [m["content"] for m in history if m["role"] == "user"] == [
        original,
        correction,
        "/start",
    ]
    assert history == [
        dict(role="user", content=original),
        *dialogue.requests[1]["messages"][-2:],
        dict(role="user", content=correction),
        *resumed["messages"][-2:],
        dict(role="assistant", content=LEVEL),
        dict(role="user", content="/start"),
    ]
    assert db.execute(
        "SELECT count(DISTINCT goal_call_id) FROM agent.text_turns"
    ).fetchone() == (2,)
