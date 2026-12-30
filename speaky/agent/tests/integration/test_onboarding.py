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
EXPERIENCE = "Какой у тебя уже есть опыт с английским?"
LEVEL = "Как ты сейчас оцениваешь свой английский?"
OFFER = "Хочешь на бесплатный пробный урок?"
REPLY = "Можно не спешить."
HELP = "Очень жаль. Помочь подобрать слова для неё?"
WORDING = "Можно написать «I’m here if you need me.»"


class Dialogue(httpx2.AsyncBaseTransport):
    def __init__(
        self,
        goals: dict[str, str] | None = None,
        *,
        reports: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.reports = reports or {}
        self.goals = goals or {GOAL: "work"}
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
        if last["role"] == "user" and (
            last["content"] in self.goals or last["content"] in self.reports
        ):
            text = last["content"]
            report = self.reports.get(text)
            call_id = (
                "call_change"
                if any(m["role"] == "tool" for m in messages)
                else "call_save"
            )
            delta["tool_calls"] = [
                {
                    "index": 0,
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": "record_profile" if report else "save_goal",
                        "arguments": json.dumps(
                            report or {"category": self.goals[text]}
                        ),
                    },
                }
            ]
            reason = "tool_calls"
        elif (
            last["role"] == "tool"
            or "Цель уже подтверждена" in messages[0]["content"]
            or '"step": "support"' in messages[0]["content"]
            or '"step": "reply"' in messages[0]["content"]
            or '"step": "wording"' in messages[0]["content"]
        ):
            prompt = messages[0]["content"]
            step = json.loads(prompt[prompt.index("{") :])["step"]
            if step in ("experience", "level", "strength", "weakness"):
                delta["content"] = {
                    "experience": EXPERIENCE,
                    "level": LEVEL,
                    "strength": "Что уже получается?",
                    "weakness": "Что пока сложно?",
                }[step]
            elif step == "support":
                delta["content"] = HELP
            elif step == "wording":
                delta["content"] = WORDING
            elif step == "reply":
                delta["content"] = REPLY
            elif step == "offer_trial":
                delta["content"] = OFFER
            elif step == "offered":
                delta["content"] = "Можно не спешить."
            else:
                delta["content"] = EXPERIENCE
        elif last["content"] == "/start":
            delta["content"] = GREETING
        else:
            delta["content"] = CLARIFY
        return self.stream(delta, reason)

    @staticmethod
    def stream(delta: dict[str, Any], reason: str) -> httpx2.Response:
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
    def __init__(self, fault: str = "", *, correction: str | None = None) -> None:
        self.correction = correction
        self.fault = fault
        self.calls: list[str] = []
        self.writes: list[dict[str, Any]] = []
        self.result: dict[str, Any] = {}
        self.grant: dict[str, Any] = {}
        self.profile: dict[str, Any] = {
            "self_reported_cefr": None,
            "self_reported_skills": [],
        }

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        assert (
            request.headers["X-Student-ID"] == "A"
            and request.headers["X-Correlation-ID"] == "trace"
        )
        path = request.url.path
        if path.endswith("/profile") and request.method == "GET":
            return httpx2.Response(
                200,
                json={
                    "profile": self.profile,
                    "context": {
                        "student_id": "A",
                        "current_cefr": None,
                        "goal": self.result.get("goal"),
                    },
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
        if self.result:
            assert self.correction == body["original_text"]
            assert self.result["operation_id"] != body["operation_id"]
            assert self.result["goal"]["original_text"] != body["original_text"]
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


def send(
    api: TestClient,
    key: str,
    text: str | list[str],
    status: int = 200,
    *,
    acknowledge: bool = True,
) -> str:
    ids = {"message_id": key, "update_id": key}
    incoming = (
        {"type": "start", **ids}
        if text == "/start"
        else {
            "type": "batch",
            "messages": [dict(ids, text=text)]
            if isinstance(text, str)
            else [
                dict(message_id=f"{key}{i}", update_id=f"{key}{i}", text=part)
                for i, part in enumerate(text)
            ],
        }
    )
    response = api.post(
        URL, json={"request_id": key, "student_id": "A", "input": incoming}
    )
    assert response.status_code == status, response.text
    if status != 200:
        return ""
    if acknowledge:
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
        assert send(api, "3", GOAL) == LEVEL
        assert send(api, "3", GOAL) == LEVEL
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
    # The additional instruction applies to this reply only. The next turn
    # restores the tool exchange and the delivered text, without that instruction.
    user, call, result, guidance = resumed["messages"][-4:]
    assert user["role"] == "user" and user["content"] == GOAL
    assert call["role"] == "assistant"
    (invocation,) = call["tool_calls"]
    assert invocation["function"]["name"] == "save_goal"
    assert result["role"] == "tool" and result["tool_call_id"] == invocation["id"]
    assert result["content"] == "Goal confirmed by Core"
    assert guidance["role"] == "system" and guidance["content"].strip()
    following = repeat["messages"]
    assert [m["role"] for m in following[-5:]] == [
        "user",
        "assistant",
        "tool",
        "assistant",
        "user",
    ]
    assert following[-5]["content"] == GOAL
    assert following[-4]["tool_calls"][0]["id"] == invocation["id"]
    assert following[-3]["tool_call_id"] == invocation["id"]
    assert following[-3]["content"] == result["content"]
    assert following[-2]["content"] == LEVEL
    assert following[-1]["content"] == "/start"
    assert [m for m in following if m["role"] == "system"] == [following[0]]
    assert guidance["content"] not in json.dumps(following, ensure_ascii=False)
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
    assert change["tools"][0]["function"]["name"] == "save_goal"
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
    assert [m["tool_call_id"] for m in history if m["role"] == "tool"] == [
        "call_save",
        "call_change",
    ]
