import asyncio
import json

import httpx2
import psycopg
import pytest

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.profile import Profile, StudentContext
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.history import PostgresHistoryRepository
from speaky_agent.runtimes.livekit.session import restored_chat

from .onboarding import Dialogue, ProfileAPI, application, facts, send
from .scheduling import COMBINED, Scheduling, TrialAPI

pytestmark = pytest.mark.usefixtures("text_env", "db")


@pytest.mark.parametrize("changed", [True, False])
def test_batch_replays_exact_arguments_once_even_without_delivery(
    changed: bool,
) -> None:
    parts = ["В школе", "на курсах"]
    report = {"experience": "  в школе  ", "start_now": False, "level": None}
    dialogue = Dialogue(reports={"\n".join(parts): report})
    core = ProfileAPI()
    if not changed:
        core.profile["experience"] = "в школе"
    with application(core, dialogue) as api:
        send(api, "1", parts, acknowledge=False)
        send(api, "1", parts, acknowledge=False)
        send(api, "2", "Ещё раз")
    assert len(core.patches) == int(changed)
    if changed:
        assert core.patches[0]["changes"] == {"experience": "в школе"}
    call, result = dialogue.requests[1]["messages"][-2:]
    assert json.loads(result["content"])["code"] == (
        "SAVED" if changed else "NO_CHANGE"
    )
    assert json.loads(call["tool_calls"][0]["function"]["arguments"]) == report
    assert dialogue.requests[2]["messages"][1:] == [
        dict(role="user", content=parts[0]),
        dict(role="user", content=parts[1]),
        call,
        result,
        dict(role="user", content="Ещё раз"),
    ]


def test_reconcile_combined_call_once_with_current_facts(database: str) -> None:
    text = "Для поездок, уровень A2"
    dialogue = Dialogue(reports={text: dict(category="travel", level="A2")})
    core = ProfileAPI("unavailable")
    core.correction = text
    core.result = {
        "operation_id": "previous",
        "goal": dict(goal_id="g1", category_id="work", original_text="Для работы"),
    }
    with application(core, dialogue) as api:
        send(api, "1", text)
    repository = PostgresHistoryRepository(Database(database, 5))
    pending, _, _ = asyncio.run(repository.history(StudentID("A")))
    assert pending and not any(item.exchanges for item in pending)
    core.profile_fault = ""
    core.profile["self_reported_cefr"] = "B2"
    with application(core, dialogue) as api:
        send(api, "2", "/start")
        send(api, "3", "/start")
    assert len(core.writes) == len(core.patches) == 1
    assert facts(dialogue)["self_reported_cefr"] == "B2"
    assert len(dialogue.requests) == 4
    for request in dialogue.requests[2:]:
        history = request["messages"]
        (call,) = [m for m in history if m.get("tool_calls")]
        (command,) = call["tool_calls"]
        assert command["id"] == "call-1"
        assert command["function"]["name"] == "save_goal"
        assert json.loads(command["function"]["arguments"]) == dialogue.reports[text]
        (result,) = [m for m in history if m["role"] == "tool"]
        assert result["tool_call_id"] == "call-1"
        assert json.loads(result["content"]) == dict(
            success=True,
            code="SAVED",
            data=dict(
                goal="travel", profile_fields=["self_reported_cefr"], trial="intro"
            ),
        )


def test_legacy_call_id_and_normalized_arguments_are_not_a_result(
    db: psycopg.Connection,
) -> None:
    core, dialogue = ProfileAPI(), Dialogue()
    with application(core, dialogue) as api:
        send(api, "1", "Путешествия")
    db.execute("""UPDATE agent.text_turns SET profile_call_id='old', profile_arguments='{}'
                  WHERE request_id='1'""")
    with application(core, dialogue) as api:
        send(api, "2", "/start")
    history = dialogue.requests[-1]["messages"]
    assert all(m["role"] != "tool" and not m.get("tool_calls") for m in history)


@pytest.mark.parametrize("loss", ["", "after", "lost"])
def test_booking_exchanges_survive_restart_in_sdk_order(
    database: str, loss: str
) -> None:
    class LostTrialResponse(TrialAPI):
        def __call__(self, request: httpx2.Request) -> httpx2.Response:
            response = super().__call__(request)
            if self.loss == "lost":
                if request.url.path.endswith("/trial") and request.method == "PUT":
                    raise httpx2.ReadError("lost after commit")
                if "/trial-operations/" in request.url.path:
                    return httpx2.Response(503)
            return response

    core, dialogue = LostTrialResponse(loss), Scheduling()
    with application(core, dialogue) as api:
        text = send(api, "1", COMBINED, acknowledge=False)
    first, saved, second, result = dialogue.requests[-1]["messages"][-4:]
    core.loss = ""
    with application(core, dialogue) as api:
        reply = send(api, "2", "/start", acknowledge=False)
    assert len(core.commands) == 1
    repository = PostgresHistoryRepository(Database(database, 5))
    history, trial, outcomes = asyncio.run(repository.history(StudentID("A")))
    items = restored_chat(
        StudentContext(Profile(None, None), tuple(history), trial, outcomes)
    ).items
    user, goal, goal_output, booking, booking_output, restart = items
    assert user.type == "message" and restart.type == "message"
    assert user.text_content == COMBINED and restart.text_content == "/start"
    for call, output, source in (
        (goal, goal_output, first),
        (booking, booking_output, second),
    ):
        assert call.type == "function_call" and output.type == "function_call_output"
        original = source["tool_calls"][0]
        assert call.call_id == output.call_id == original["id"]
        assert call.name == output.name == original["function"]["name"]
        assert call.arguments == original["function"]["arguments"]
    assert goal_output.type == "function_call_output"
    assert booking_output.type == "function_call_output"
    assert goal_output.output == saved["content"]
    if loss == "lost":
        assert json.loads(result["content"])["code"] == "UNKNOWN"
        assert json.loads(booking_output.output) == dict(
            success=True, code="CONFIRMED", data=dict(message=reply)
        )
    else:
        assert booking_output.output == result["content"]
        assert json.loads(booking_output.output)["data"]["message"] == text
