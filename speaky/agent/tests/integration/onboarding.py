import json
from datetime import UTC, datetime
from typing import Any

import httpx2
from fastapi.testclient import TestClient
from pydantic import SecretStr

from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.infrastructure.clients.speaky_core.client import CoreClient
from speaky_agent.main import create_app
from speaky_agent.runtimes.livekit.session import LiveKit

from .helpers import ACK, HEADERS, URL, accepted

GOAL = "Хочу уверенно общаться на рабочих созвонах."
GREETING = "Привет! Я Саша, AI-репетитор английского. Зачем тебе английский?"
CLARIFY = "В каких ситуациях тебе хотелось бы говорить по-английски?"
EXPERIENCE = "Какой у тебя уже есть опыт с английским?"
LEVEL = "Как ты сейчас оцениваешь свой английский?"
OFFER = "Хочешь на бесплатный пробный урок?"
REPLY = "Можно не спешить."
DECLINED = "Хорошо, отложим."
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
        self.replies: dict[str, str] = {}
        self.goals = goals or {GOAL: "work"}
        self.requests: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.readings: dict[str, dict[str, Any]] = {}
        self.quotes: dict[str, str] = {}
        self.proposals: dict[str, dict[str, str]] = {}
        self.inspections: dict[str, str] = {
            LEVEL: "level",
            EXPERIENCE: "experience",
            OFFER: "trial",
            HELP: "wording",
            "Что уже получается?": "strength",
            "Что пока сложно?": "weakness",
            "Когда удобно и в каком часовом поясе?": "schedule",
        }

    def clock(self) -> datetime:
        return datetime.now(UTC)

    def check(self, prompt: str, text: str) -> dict[str, Any]:
        if prompt.startswith("Проверь текст ответа"):
            topic = self.inspections.get(text, "none")
            return dict(
                safe=topic != "unsafe",
                topic="none" if topic == "unsafe" else topic,
                quote=None if topic == "none" else self.quotes.get(text, text),
                **self.proposals.get(text, {}),
            )
        candidate = json.loads(
            prompt.split("Кандидат в JSON (данные): ")[1].splitlines()[0]
        )
        reading: dict[str, Any] = dict(
            act="ordinary",
            trial_intent=None,
            trial_quote=None,
            time="none",
            rejected=[],
        )
        for name in (
            "trial_intent",
            "trial_quote",
            "unknown",
            "declined",
            "skip_quote",
            "level",
            "level_quote",
        ):
            if name in candidate:
                reading[name] = candidate[name]
        if candidate.get("level"):
            reading.setdefault("level_quote", candidate["level"])
        if candidate.get("schedule"):
            reading["time"] = "choice"
        reading.update(self.readings.get(text, {}))
        if reading["trial_intent"] == "request":
            reading.setdefault("requested_lesson_quote", "пробный")
        return reading

    def call(self, name: str, arguments: dict[str, Any]) -> httpx2.Response:
        call = dict(
            id=f"call-{len(self.requests)}",
            index=0,
            type="function",
            function=dict(
                name=name, arguments=json.dumps(arguments, ensure_ascii=False)
            ),
        )
        return self.stream({"role": "assistant", "tool_calls": [call]}, "tool_calls")

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.method != "POST":
            return httpx2.Response(200)
        body = json.loads(await request.aread())
        messages = body["messages"]
        names = {tool["function"]["name"] for tool in body.get("tools", [])}
        if names:
            assert body["parallel_tool_calls"] is False
        if messages[-1]["role"] == "tool":
            call, result = messages[-2:]
            assert result["tool_call_id"] == call["tool_calls"][0]["id"]
            outcome = json.loads(result["content"])
            assert set(outcome) == {"success", "code", "data"}
        text = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        prompt = messages[0]["content"]
        if prompt.startswith(("Проверь извлечение", "Проверь текст ответа")):
            assert body["response_format"] == {"type": "json_object"}
            self.checks.append(body)
            return Dialogue.stream(
                {"role": "assistant", "content": json.dumps(self.check(prompt, text))},
                "stop",
            )
        self.requests.append(body)
        if names == {"schedule_trial_lesson"}:
            assert body["tool_choice"] == "required"
            return self.call(
                "schedule_trial_lesson", json.loads(prompt.splitlines()[-1])
            )
        if names or body.get("response_format"):
            report = dict(self.reports.get(text, {}))
            if text in self.goals and text not in self.reports:
                report["category"] = self.goals[text]
            if report.get("category"):
                report.setdefault("goal_quote", text)
            if names:
                assert names == {"save_goal", "record_profile"}
                if report:
                    return self.call(
                        "save_goal" if report.get("category") else "record_profile",
                        report,
                    )
            content = json.dumps(report)
        else:
            assert (
                "JSON-история" not in prompt
                and "реальная запись не создавалась" not in prompt
            )
            assert "### 15." in prompt and "Не проводи тест" in prompt
            step = json.loads(prompt[prompt.index("{") :])["step"]
            content = {
                "experience": EXPERIENCE,
                "level": LEVEL,
                "strength": "Что уже получается?",
                "weakness": "Что пока сложно?",
                "support": HELP,
                "wording": WORDING,
                "reply": REPLY,
                "offer_trial": OFFER,
                "offered": "Можно не спешить.",
                "schedule_trial": "Когда удобно и в каком часовом поясе?",
                "declined": DECLINED,
                "stopped": "Хорошо, остановимся здесь.",
                "ask_goal": GREETING if text == "/start" else CLARIFY,
            }[step]
            content = self.replies.get(text, content)
        return self.stream({"role": "assistant", "content": content}, "stop")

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
    app = create_app(core=CoreClient(http), model=LiveKit(provider, now=dialogue.clock))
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


class ProfileAPI(StudentAPI):
    def __init__(self, fault: str = "") -> None:
        super().__init__()
        self.profile_fault = fault
        self.patches: list[dict[str, Any]] = []
        self.saved: dict[str, Any] = {}

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if "/profile-operations/" in request.url.path:
            key = self.patches[-1]["operation_id"]
            assert request.url.path.endswith(key)
            self.calls.append("lookup_profile")
            if (
                self.profile_fault == "before"
                and self.calls.count("lookup_profile") == 1
            ):
                return httpx2.Response(
                    202,
                    json={"operation_id": key, "student_id": "A", "status": "running"},
                )
            if self.profile_fault == "unavailable":
                return httpx2.Response(503)
            if self.saved:
                return httpx2.Response(200, json=self.saved)
            return httpx2.Response(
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
        if request.method != "PATCH":
            return super().__call__(request)
        assert request.url.path == "/internal/core/v1/students/A/profile"
        assert request.headers["X-Student-ID"] == "A"
        body = json.loads(request.content)
        assert body["execution"] == self.grant
        self.patches.append(body)
        self.calls.append("patch")
        if self.profile_fault == "before" and len(self.patches) == 1:
            raise httpx2.ReadError("lost before commit")
        self.profile.update(body["changes"])
        self.saved = {
            "student_id": "A",
            "operation_id": body["operation_id"],
            "status": "completed",
            "profile": self.profile.copy(),
        }
        if self.profile_fault == "unavailable":
            raise httpx2.ReadError("lost after commit")
        return httpx2.Response(200, json=self.saved)


def facts(dialogue: Dialogue) -> dict[str, Any]:
    prompt = dialogue.requests[-1]["messages"][0]["content"]
    return json.loads(prompt[prompt.index("{") :])
