import json
from datetime import UTC, datetime
from typing import Any

import httpx2

from .onboarding import Dialogue, StudentAPI

REQUEST = "сразу на пробный"
CHOICE = "завтра в 7"
EVENING = "вечером по Москве"
NEW_TIME = "тогда в 20:30"
COMBINED = f"Для работы, {REQUEST}, {CHOICE} {EVENING}"
AGREED = dict(
    day="tomorrow",
    day_quote="завтра",
    clock="07:00",
    clock_quote="7",
    period="pm",
    period_quote="вечером",
    zone_quote="Москве",
    timezone="Europe/Moscow",
)


class Scheduling(Dialogue):
    def __init__(self) -> None:
        self.choices: dict[str, dict[str, str | None]] = {
            text: dict(AGREED) for text in (CHOICE, EVENING, COMBINED, "вечером")
        }
        self.choices[NEW_TIME] = {
            **AGREED,
            "clock": "20:30",
            "period": "24h",
            "clock_quote": "20:30",
            "period_quote": None,
        }
        self.now = datetime(2030, 1, 1, 22, 30, tzinfo=UTC)
        super().__init__(
            reports={
                REQUEST: {"trial_intent": "request", "trial_quote": REQUEST},
                COMBINED: {
                    "category": "work",
                    "goal_quote": "Для работы",
                    "trial_intent": "request",
                    "trial_quote": REQUEST,
                },
            }
        )

    def clock(self) -> datetime:
        return self.now

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            body = json.loads(await request.aread())
            if body["messages"][0]["content"].startswith("Проверь"):
                return await super().handle_async_request(request)
            if any(
                t["function"]["name"] == "record_profile" for t in body.get("tools", [])
            ):
                assert self.now.isoformat() in body["messages"][0]["content"]
                text = body["messages"][-1]["content"]
                if text in self.choices:
                    self.reports.setdefault(text, {})["schedule"] = self.choices[text]
            elif "Запись не создана." in body["messages"][0]["content"]:
                self.requests.append(body)
                assert not body.get("tools")
                if "Неизвестно, утро или вечер" in body["messages"][0]["content"]:
                    reply = "Семь — это утро или вечер?"
                elif "Неизвестен часовой пояс" in body["messages"][0]["content"]:
                    reply = "А в каком часовом поясе?"
                elif "Сейчас начать звонок нельзя" in body["messages"][0]["content"]:
                    reply = "Сейчас из чата начать нельзя. Когда удобно позже?"
                else:
                    reply = "Уточни, пожалуйста, дату, время и часовой пояс?"
                return self.stream({"role": "assistant", "content": reply}, "stop")
        return await super().handle_async_request(request)


class TrialAPI(StudentAPI):
    def __init__(self, fault: str = "") -> None:
        super().__init__()
        self.loss = fault
        self.commands: list[dict[str, Any]] = []
        self.saved: dict[str, Any] = {}
        self.lookups: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        error: dict[str, Any] = {
            "request_id": "r",
            "correlation_id": "trace",
            "error": {"code": "NOT_FOUND", "message": "not found", "retryable": False},
        }
        if "/trial-operations/" in path:
            self.lookups.append(path.split("/")[-1])
            if self.loss == "before_unavailable" or (
                self.loss == "after" and self.saved
            ):
                return httpx2.Response(503)
            if not self.saved:
                return httpx2.Response(404, json=error)
            return httpx2.Response(200, json=self.saved)
        if not path.endswith("/trial"):
            return super().__call__(request)
        assert request.headers["X-Student-ID"] == "A"
        if request.method == "GET":
            return httpx2.Response(
                200, json={"student_id": "A", "lesson": self.saved["lesson"]}
            )
        body = json.loads(request.content)
        assert request.method == "PUT"
        assert body.pop("execution") == self.grant
        self.commands.append(body)
        if self.loss == "after" and len(self.commands) == 1:
            error["error"]["code"] = "LESSON_CONFLICT"
            return httpx2.Response(409, json=error)
        if self.loss in ("before", "before_unavailable") and len(self.commands) == 1:
            raise httpx2.ReadError("before commit")
        self.saved = {
            "operation_id": body["operation_id"],
            "student_id": "A",
            "status": "completed",
            "lesson": {
                "lesson_id": "trial",
                "lesson_type": "trial",
                "status": "scheduled",
                "starts_at": body["starts_at"],
                "timezone": body["timezone"],
                "duration_minutes": 20,
            },
        }
        if self.loss == "after":
            raise httpx2.ReadError("after commit")
        return httpx2.Response(200, json=self.saved)
