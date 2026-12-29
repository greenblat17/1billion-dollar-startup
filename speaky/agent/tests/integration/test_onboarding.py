import json
from typing import Any

import httpx2
import psycopg
import pytest
from fastapi.testclient import TestClient
from livekit.agents import Agent
from pydantic import SecretStr

from speaky_agent.domain.onboarding import Stage
from speaky_agent.domain.profile import Profile
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.infrastructure.clients.speaky_core.client import CoreClient
from speaky_agent.main import create_app
from speaky_agent.runtimes.livekit.onboarding import GoalTool
from speaky_agent.runtimes.livekit.session import LiveKit

from .helpers import ACK, HEADERS, URL, accepted

GOAL = "Хочу уверенно общаться на рабочих созвонах."
GREETING = "Привет! Я Саша, AI-репетитор английского. Зачем тебе английский?"
CLARIFY = "В каких ситуациях тебе хотелось бы говорить по-английски?"
NEXT = "Давай разберём рабочий созвон. С чего обычно начинается встреча?"


class Dialogue(httpx2.AsyncBaseTransport):
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.method != "POST":
            return httpx2.Response(200)
        body = json.loads(await request.aread())
        self.requests.append(body)
        messages = body["messages"]
        last = messages[-1]
        delta: dict[str, Any] = {"role": "assistant"}
        reason = "stop"
        if last["role"] == "tool" or "Цель уже подтверждена" in messages[0]["content"]:
            delta["content"] = NEXT
        elif last["content"] == GOAL:
            delta["tool_calls"] = [
                {
                    "index": 0,
                    "id": "call_save",
                    "type": "function",
                    "function": {
                        "name": "save_goal",
                        "arguments": json.dumps({"category": "work"}),
                    },
                }
            ]
            reason = "tool_calls"
        elif last["content"] == "/start":
            delta["content"] = GREETING
        else:
            delta["content"] = CLARIFY
        data = ""
        for part, end, usage in [
            (delta, None, None),
            ({}, reason, None),
            (
                {"role": "assistant", "content": ""},
                reason,
                {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            ),
        ]:
            event = {
                "usage": usage,
                "id": "chatcmpl-demo",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "synthetic",
                "choices": [{"index": 0, "delta": part, "finish_reason": end}],
            }
            data += f"data: {json.dumps(event)}\n\n"
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=data + "data: [DONE]\n\n",
        )


class StudentAPI:
    def __init__(self, fault: str = "") -> None:
        self.fault = fault
        self.calls: list[str] = []
        self.writes: list[dict[str, Any]] = []
        self.result: dict[str, Any] = {}
        self.grant: dict[str, Any] = {}

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        assert (
            request.headers["X-Student-ID"] == "A"
            and request.headers["X-Correlation-ID"] == "trace"
        )
        path = request.url.path
        if path.endswith("/context"):
            return httpx2.Response(
                200,
                json={
                    "student_id": "A",
                    "current_cefr": None,
                    "goal": self.result.get("goal"),
                },
            )
        if "/operations/" in path:
            self.calls.append("lookup")
            assert path.endswith(self.writes[0]["operation_id"])
            return (
                httpx2.Response(200, json=self.result)
                if self.result
                else httpx2.Response(
                    404,
                    json={
                        "request_id": "r",
                        "correlation_id": "trace",
                        "error": {
                            "code": "NOT_FOUND",
                            "message": "not found",
                            "retryable": False,
                        },
                    },
                )
            )
        body = json.loads(request.content)
        ack = {
            "student_id": "A",
            "status": "completed",
            "operation_id": body["operation_id"],
        }
        if path.endswith("/execution"):
            action = body["action"]
            self.calls.append(action)
            if action == self.fault:
                return httpx2.Response(403)
            if action == "renew":
                assert (
                    self.grant["lease_expires_at"]
                    < body["execution"]["lease_expires_at"]
                )
            self.grant = body["execution"]
            return httpx2.Response(200, json=ack)
        assert path.endswith("/goal") and body["execution"] == self.grant
        self.calls.append("write")
        self.writes.append(body)
        if self.fault == "write":
            return httpx2.Response(403)
        if self.fault == "before" and len(self.writes) == 1:
            raise httpx2.ReadError("lost before commit")
        assert not self.result
        self.result = ack | {
            "goal": {
                "goal_id": "g1",
                "category_id": body["category_id"],
                "original_text": body["original_text"],
            }
        }
        if self.fault == "after":
            raise httpx2.ReadError("lost after commit")
        return httpx2.Response(200, json=self.result)


def application(core: StudentAPI, dialogue: Dialogue) -> TestClient:
    http = httpx2.AsyncClient(
        base_url="https://core", transport=httpx2.MockTransport(core)
    )
    provider = OpenRouter(SecretStr("synthetic"), "synthetic", 5, 0, dialogue)
    app = create_app(core=CoreClient(http), model=LiveKit(provider))
    return TestClient(app, base_url="https://agent", headers=HEADERS)


def send(api: TestClient, key: str, text: str, status: int = 200) -> str:
    ids = {"message_id": key, "update_id": key}
    incoming = (
        {"type": "start", **ids}
        if text == "/start"
        else {"type": "batch", "messages": [dict(ids, text=text)]}
    )
    response = api.post(
        URL, json={"request_id": key, "student_id": "A", "input": incoming}
    )
    assert response.status_code == status, response.text
    if status != 200:
        return ""
    assert api.post(ACK, json=accepted(response.json())).status_code == 200
    return response.json()["messages"][0]["text"]


@pytest.mark.usefixtures("text_env")
@pytest.mark.parametrize("fault", ["after", "before"])
def test_goal_dialogue(db: psycopg.Connection, fault: str) -> None:
    core, dialogue = StudentAPI(fault), Dialogue()
    with application(core, dialogue) as api:
        assert send(api, "1", "/start") == GREETING
        if fault == "after":
            assert send(api, "2", "Надо подтянуть английский") == CLARIFY
        assert not core.calls
        assert send(api, "3", GOAL) == NEXT
        assert send(api, "3", GOAL) == NEXT
        assert send(api, "4", "/start") == NEXT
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
    schema = clear["tools"][0]["function"]["parameters"]["properties"]
    assert set(schema) == {"category"}
    assert set(schema["category"]["enum"]) == {
        "work",
        "study",
        "travel",
        "relocation",
        "exams",
        "everyday",
        "other",
    }
    assert (
        resumed["messages"][-1]["role"] == "tool"
        and "confirmed" in resumed["messages"][-1]["content"]
    )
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
    assert not core.result and len(dialogue.requests) == 1
    assert db.execute(
        "SELECT onboarding_version FROM agent.conversations"
    ).fetchone() == (0,)


@pytest.mark.usefixtures("text_env")
def test_stale_step_stops_until_recovery(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, dialogue = StudentAPI(), Dialogue()
    stale_action_denied = False

    async def interrupt(tool: GoalTool, agent: Agent, profile: Profile) -> Stage:
        nonlocal stale_action_denied
        assert db.execute(
            "SELECT onboarding_version FROM agent.conversations"
        ).fetchone() == (1,)
        with pytest.raises(RuntimeError, match="Stale goal write"):
            await tool.workflow.save("travel", "stale", "stale-call")
        stale_action_denied = True
        return Stage.ASK_GOAL

    with application(core, dialogue) as api:
        with monkeypatch.context() as patch:
            patch.setattr(GoalTool, "apply", interrupt)
            send(api, "1", GOAL, status=500)
        assert stale_action_denied
        assert len(dialogue.requests) == 1
        assert core.calls == ["register", "write", "release"]
        assert send(api, "2", "/start") == NEXT
    assert len(dialogue.requests) == 2 and not dialogue.requests[-1].get("tools")
    assert GOAL in dialogue.requests[-1]["messages"][0]["content"]
    assert len(core.writes) == 1
