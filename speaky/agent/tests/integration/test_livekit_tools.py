import asyncio
import json
from collections.abc import Callable
from typing import Any, Literal, Protocol

import httpx2
import psycopg
import pytest
from livekit.agents import AgentSession, FunctionToolsExecutedEvent
from livekit.agents.voice import SpeechHandle
from pydantic import SecretStr

from speaky_agent.dependencies import build_runtime
from speaky_agent.domain.ids import MessageID, RequestID, StudentID, UpdateID
from speaky_agent.domain.turn import Batch, Message, Turn
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.infrastructure.clients.speaky_core.client import CoreClient
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.turn import PostgresTurnRepository
from speaky_agent.runtimes.livekit import session

from .helpers import URL
from .onboarding import CLARIFY, GOAL, LEVEL, Dialogue, ProfileAPI, application, send
from .scheduling import AGREED, COMBINED, REQUEST, Scheduling, TrialAPI

pytestmark = pytest.mark.usefixtures("text_env", "db")


class ToolEvents(Protocol):
    def on(
        self,
        event: Literal["function_tools_executed"],
        callback: Callable[[FunctionToolsExecutedEvent], None],
    ) -> object: ...


def watch(
    sdk: ToolEvents, callback: Callable[[FunctionToolsExecutedEvent], None]
) -> None:
    sdk.on("function_tools_executed", callback)


@pytest.mark.parametrize(
    "fault",
    [
        "wrong_stage",
        "parallel",
        "truncated",
        "broken_json",
        "text",
        "identity",
        "invalid_category",
    ],
)
def test_invalid_command_has_no_effect(fault: str, db: psycopg.Connection) -> None:
    class InvalidProvider(Dialogue):
        @staticmethod
        def stream(delta: dict[str, Any], reason: str) -> httpx2.Response:
            if calls := delta.get("tool_calls"):
                call = calls[0]
                function = call["function"]
                if fault == "wrong_stage":
                    function.update(name="schedule_trial_lesson", arguments="{}")
                elif fault == "parallel":
                    calls.append(dict(call, id="second", index=1))
                elif fault == "truncated":
                    reason = "length"
                elif fault == "broken_json":
                    function["arguments"] = function["arguments"][:-1]
                elif fault == "text":
                    delta = dict(role="assistant", content=function["arguments"])
                    reason = "stop"
                elif fault == "invalid_category":
                    function["arguments"] = json.dumps(dict(category="invalid"))
                elif fault == "identity":
                    function["arguments"] = json.dumps(
                        dict(
                            json.loads(function["arguments"]),
                            student_id="another",
                            operation_id="spoofed",
                        )
                    )
            return Dialogue.stream(delta, reason)

    dialogue, core = InvalidProvider(), ProfileAPI()
    with application(core, dialogue) as api:
        assert send(api, "1", GOAL) == (
            json.dumps(dict(category="work"), ensure_ascii=False)
            if fault == "text"
            else session.INVALID_WRITE
        )
    assert not core.calls and not core.writes and not core.patches
    assert db.execute(
        "SELECT goal_call_id, profile_call_id, trial_operation_id FROM agent.text_turns"
    ).fetchone() == (None, None, None)


@pytest.mark.parametrize("fault", ["instant", "zone", "id", "no_call", "old_tool"])
def test_booking_requires_the_agreed_time_and_a_fresh_sdk_call(
    fault: str, db: psycopg.Connection
) -> None:
    class AlteredBooking(Scheduling):
        def call(self, name: str, arguments: dict[str, Any]) -> httpx2.Response:
            if name == "schedule_trial_lesson":
                if fault == "instant":
                    arguments["starts_at"] = "2030-01-03T16:30:00Z"
                elif fault == "zone":
                    arguments["timezone"] = "Europe/Minsk"
                elif fault == "id":
                    arguments["execution_epoch"] = 42
                elif fault == "old_tool":
                    return super().call("record_profile", {"experience": "Для работы"})
                else:
                    return self.reply("Вы записаны!")
            return super().call(name, arguments)

    dialogue, core = AlteredBooking(), TrialAPI()
    with application(core, dialogue) as api:
        assert "Не удалось подтвердить запись" in send(api, "1", COMBINED)
        assert not api.get(URL + "/1").json()["final_message_id"]
    assert len(core.writes) == 1 and not core.commands
    assert db.execute(
        "SELECT goal_outcome, trial_decision, trial_operation_id FROM agent.text_turns"
    ).fetchone() == ("confirmed", "consented", None)


def test_sdk_call_id_is_only_for_tool_history(db: psycopg.Connection) -> None:
    dialogue, core = Dialogue(reports={"уровень B1": {"level": "B1"}}), ProfileAPI()
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", "уровень B1")
    assert len(core.patches) == 1
    extraction, response = dialogue.requests[-2:]
    for tool in extraction["tools"]:
        properties = tool["function"]["parameters"]["properties"]
        assert not set(properties).intersection(
            {"student_id", "operation_id", "turn_id", "execution", "execution_epoch"}
        )
    call, result = response["messages"][-2:]
    assert call["tool_calls"][0]["function"]["name"] == "record_profile"
    assert result["role"] == "tool"
    assert result["tool_call_id"] == call["tool_calls"][0]["id"] == "call-3"
    assert json.loads(result["content"])["code"] == "SAVED"
    assert db.execute(
        "SELECT profile_call_id, profile_operation_id::text FROM agent.text_turns WHERE request_id='2'"
    ).fetchone() == ("call-3", core.patches[0]["operation_id"])
    assert core.patches[0]["operation_id"] not in json.dumps(response)


@pytest.mark.parametrize(
    ("loss", "code"),
    [
        ("", "CONFIRMED"),
        ("after", "LESSON_CONFLICT"),
        ("before_unavailable", "UNKNOWN"),
    ],
)
def test_sdk_booking_result_matches_core(
    loss: str, code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: list[tuple[str, dict[str, Any]]] = []
    generate = AgentSession[None].generate_reply

    def capture(event: FunctionToolsExecutedEvent) -> None:
        for call, output in event.zipped():
            observed.append((call.name, json.loads(output.output)))

    def observe(sdk: AgentSession[None], **kwargs: Any) -> SpeechHandle:
        watch(sdk, capture)
        return generate(sdk, **kwargs)

    monkeypatch.setattr(AgentSession, "generate_reply", observe)

    class UntrustedContinuation(Scheduling):
        def reply(self, text: str) -> httpx2.Response:
            return super().reply("Вы записаны на 21:00!")

    core = TrialAPI(loss)
    dialogue = UntrustedContinuation()
    with application(core, dialogue) as api:
        text = send(api, "1", COMBINED)
        assert "21:00" not in text
        assert bool(api.get(URL + "/1").json()["final_message_id"]) == (
            code == "CONFIRMED"
        )
    assert len(core.commands) == 1
    first, last = observed
    assert len(dialogue.requests) == 3
    assert [
        json.loads(m["content"])["code"]
        for m in dialogue.requests[-1]["messages"]
        if m["role"] == "tool"
    ] == ["SAVED", code]
    assert not dialogue.requests[-1].get("tools")

    assert first[0] == "save_goal" and first[1]["code"] == "SAVED"
    assert last == (
        "schedule_trial_lesson",
        {
            "success": code == "CONFIRMED",
            "code": code,
            "data": {"message": text},
        },
    )


@pytest.mark.parametrize(
    ("intent", "decision"), [("stop", "stopped"), ("decline", "declined")]
)
def test_sdk_pause_revokes_consent_across_restart(
    intent: str, decision: str, db: psycopg.Connection
) -> None:
    core, dialogue = TrialAPI(), Scheduling()
    text = "Остановись." if intent == "stop" else "Не хочу урок."
    dialogue.reports.setdefault(text, {}).update({"trial": intent})
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", REQUEST)
        reply = send(api, "3", text)
        assert "?" not in reply
    with application(core, dialogue) as api:
        time = "завтра в 7 вечером по Москве"
        dialogue.choices[time] = dict(AGREED)
        send(api, "4", time)
    assert not core.commands
    assert db.execute(
        "SELECT trial_decision,profile_call_id FROM agent.text_turns WHERE request_id='3'"
    ).fetchone() == (decision, "call-5")


@pytest.mark.parametrize("with_goal", [False, True])
def test_sdk_owns_the_turn(monkeypatch: pytest.MonkeyPatch, with_goal: bool) -> None:
    trace: list[str] = []
    generate = AgentSession[None].generate_reply

    def observe(sdk: AgentSession[None], **kwargs: Any) -> SpeechHandle:
        trace.append("generate_reply")

        def executed(event: FunctionToolsExecutedEvent) -> None:
            for call, output in event.zipped():
                trace.append(f"{call.name} → {json.loads(output.output)['code']}")

        watch(sdk, executed)
        return generate(sdk, **kwargs)

    class TracedDialogue(Dialogue):
        async def handle_async_request(
            self, request: httpx2.Request
        ) -> httpx2.Response:
            if request.method == "POST":
                messages = json.loads(await request.aread())["messages"]
                trace.append("LLM ← " + messages[-1]["role"])
            return await super().handle_async_request(request)

    monkeypatch.setattr(AgentSession, "generate_reply", observe)
    core, dialogue = ProfileAPI(), TracedDialogue()
    text = GOAL if with_goal else "Хочу говорить свободно"
    with application(core, dialogue) as api:
        answer = send(api, "1", text)
        assert answer == (LEVEL if with_goal else CLARIFY)
        assert send(api, "1", text) == answer
    assert len(core.writes) == int(with_goal)
    assert trace == ["generate_reply", "LLM ← user"] + (
        ["save_goal → SAVED", "LLM ← tool"] if with_goal else []
    )
    print(" → ".join([*trace, answer]))


def test_transport_loss_after_booking_keeps_the_core_result_and_final_ack(
    db: psycopg.Connection,
) -> None:
    class LostContinuation(Scheduling):
        async def handle_async_request(
            self, request: httpx2.Request
        ) -> httpx2.Response:
            if request.method == "POST":
                body = json.loads(await request.aread())
                if body["messages"][-1]["role"] == "tool" and not body.get("tools"):
                    self.requests.append(body)
                    raise httpx2.ConnectError(
                        "model offline after booking", request=request
                    )
            return await super().handle_async_request(request)

    core, dialogue = TrialAPI(), LostContinuation()
    with application(core, dialogue) as api:
        text = send(api, "1", COMBINED, acknowledge=False)
        final = api.get(URL + "/1").json()
        assert final["final_message_id"] == final["messages"][0]["message_id"]
        assert not db.execute(
            "SELECT 1 FROM agent.messages WHERE workflow_completed_at IS NOT NULL"
        ).fetchall()
    with application(core, dialogue) as api:
        assert send(api, "1", COMBINED) == text
        assert api.get(URL + "/1").json() == final
        assert "19:00" in send(api, "2", "/start")
        assert not api.get(URL + "/2").json()["final_message_id"]
    assert len(core.commands) == 1 and len(dialogue.requests) == 3
    call, result = dialogue.requests[-1]["messages"][-2:]
    assert call["tool_calls"][0]["function"]["name"] == "schedule_trial_lesson"
    assert result["tool_call_id"] == call["tool_calls"][0]["id"]
    assert json.loads(result["content"]) == dict(
        success=True, code="CONFIRMED", data=dict(message=text)
    )
    assert "03.01.2030 в 19:00 (Europe/Moscow)" in text
    assert db.execute(
        "SELECT message_id FROM agent.messages WHERE workflow_completed_at IS NOT NULL"
    ).fetchall() == [(final["final_message_id"],)]


def test_cancel_after_booking_propagates_and_restart_recovers_one_lesson(
    database: str,
    db: psycopg.Connection,
) -> None:
    core = TrialAPI()
    entered = asyncio.Event()

    class PausedContinuation(Scheduling):
        async def handle_async_request(
            self, request: httpx2.Request
        ) -> httpx2.Response:
            if request.method == "POST":
                body = json.loads(await request.aread())
                if body["messages"][-1]["role"] == "tool" and not body.get("tools"):
                    assert (
                        json.loads(body["messages"][-1]["content"])["code"]
                        == "CONFIRMED"
                    )
                    entered.set()
                    await asyncio.Event().wait()
            return await super().handle_async_request(request)

    async def cancel() -> None:
        transport = PausedContinuation()
        model = session.LiveKit(
            OpenRouter(SecretStr("synthetic"), "synthetic", 5, 0, transport),
            now=transport.clock,
        )
        async with httpx2.AsyncClient(
            base_url="https://core", transport=httpx2.MockTransport(core)
        ) as http:
            runtime = build_runtime(
                PostgresTurnRepository(Database(database, 5), 30, now=transport.clock),
                core=CoreClient(http),
                model=model,
                timeout=20,
            )
            incoming = Batch((Message(UpdateID("1"), MessageID("1"), COMBINED),))
            task = asyncio.create_task(
                runtime.run(Turn(RequestID("1"), StudentID("A"), incoming), "trace")
            )
            await asyncio.wait_for(entered.wait(), 15)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert task.cancelled()

    asyncio.run(cancel())
    assert db.execute(
        "SELECT status,trial_outcome FROM agent.text_turns"
    ).fetchall() == [("failed", "confirmed")]
    assert not db.execute(
        "SELECT 1 FROM agent.messages WHERE role='assistant'"
    ).fetchall()
    restarted = Scheduling()
    with application(core, restarted) as api:
        assert "19:00" in send(api, "2", "/start")
        assert api.get(URL + "/2").json()["final_message_id"]
    assert not restarted.requests and len(core.commands) == 1
