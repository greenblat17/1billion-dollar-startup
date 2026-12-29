import json
from datetime import UTC, datetime
from typing import Any

import httpx2
import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.infrastructure.clients.speaky_core.client import CoreClient
from speaky_agent.main import create_app
from speaky_agent.runtimes.livekit.session import LiveKit

from .helpers import ACK, HEADERS, URL, accepted
from .test_onboarding import GOAL, Dialogue, StudentAPI, send

pytestmark = pytest.mark.usefixtures("text_env", "db")
REQUEST = "сразу на пробный"
CHOICE = "завтра в 7"
EVENING = "вечером по Москве"
NEW_TIME = "тогда в 20:30"
COMBINED = f"Для работы, {REQUEST}, {CHOICE} {EVENING}"
AGREED = dict(
    day="tomorrow",
    day_quote="завтра",
    clock="7",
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
            "period": None,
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

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            body = json.loads(await request.aread())
            tools = [t["function"]["name"] for t in body.get("tools", [])]
            if "schedule_trial_lesson" in tools:
                assert self.now.isoformat() in body["messages"][0]["content"]
                text = next(
                    m["content"]
                    for m in reversed(body["messages"])
                    if m["role"] == "user"
                )
                if text in self.choices:
                    self.requests.append(body)
                    args = self.choices[text]
                    call = {
                        "index": 0,
                        "id": "call_trial",
                        "type": "function",
                        "function": {
                            "name": "schedule_trial_lesson",
                            "arguments": json.dumps(args),
                        },
                    }
                    return self.stream(
                        {"role": "assistant", "tool_calls": [call]}, "tool_calls"
                    )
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


def app(core: TrialAPI, dialogue: Scheduling) -> TestClient:
    http = httpx2.AsyncClient(
        base_url="https://core", transport=httpx2.MockTransport(core)
    )
    provider = OpenRouter(SecretStr("synthetic"), "synthetic", 5, 0, dialogue)
    live = LiveKit(provider, now=lambda: dialogue.now)
    return TestClient(
        create_app(core=CoreClient(http), model=live),
        base_url="https://agent",
        headers=HEADERS,
    )


@pytest.mark.parametrize("loss", ["", "before"])
def test_only_the_original_final_ack_completes_onboarding(
    db: psycopg.Connection, loss: str
) -> None:
    core, dialogue = TrialAPI(loss), Scheduling()
    with app(core, dialogue) as api:
        send(api, "1", REQUEST)
        assert all(
            t["function"]["name"] != "schedule_trial_lesson"
            for req in dialogue.requests
            for t in req.get("tools", [])
        )
        send(api, "2", GOAL)
        assert [t["function"]["name"] for t in dialogue.requests[-1]["tools"]] == [
            "schedule_trial_lesson"
        ]
        assert "утро или вечер" in send(api, "3", CHOICE)
        assert "часовом поясе" in send(api, "zone", "вечером")
        assert not core.commands
        text = send(api, "4", EVENING, acknowledge=False)
        assert "03.01.2030 в 19:00 (Europe/Moscow)" in text
        assert send(api, "4", EVENING, acknowledge=False) == text
        final = api.get(URL + "/4").json()
        workflow = final["workflow_instance_id"]
        assert (workflow,) == db.execute(
            "SELECT onboarding_id::text FROM agent.conversations"
        ).fetchone()
        assert final["final_message_id"] == final["messages"][0]["message_id"]
        ack = accepted(final)
        assert (
            api.post(
                ACK, json=ack | {"outcome": "unknown", "external_message_id": None}
            ).status_code
            == 200
        )
    count = len(dialogue.requests)
    with app(core, dialogue) as api:
        assert send(api, "5", "/start") != text
        assert not api.get(URL + "/5").json()["final_message_id"]
        assert not db.execute(
            "SELECT 1 FROM agent.messages WHERE workflow_completed_at IS NOT NULL"
        ).fetchall()
        assert api.post(ACK, json=ack).status_code == 200
        assert db.execute(
            "SELECT workflow_instance_id FROM agent.messages WHERE workflow_completed_at IS NOT NULL"
        ).fetchall() == [(workflow,)]
        assert "19:00" in send(api, "6", NEW_TIME)
    assert len(dialogue.requests) == count
    assert len(core.commands) == (2 if loss else 1)
    assert core.commands[0] == core.commands[-1]
    assert core.commands[0]["starts_at"] == "2030-01-03T16:00:00Z"


@pytest.fixture
def lost_booking() -> tuple[TrialAPI, Scheduling]:
    core, dialogue = TrialAPI("before_unavailable"), Scheduling()
    with app(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", REQUEST)
        send(api, "3", CHOICE)
        assert "проверить" in send(api, "4", EVENING)
        assert not api.get(URL + "/4").json()["final_message_id"]
    assert not core.saved
    assert core.lookups == [core.commands[0]["operation_id"]]
    core.loss = ""
    return core, dialogue


@pytest.mark.parametrize(
    ("text", "intent", "decision"),
    [("нет, позже", "decline", "declined"), ("остановись", "stop", "stopped")],
)
def test_missing_trial_honours_pause_after_restart(
    lost_booking: tuple[TrialAPI, Scheduling],
    db: psycopg.Connection,
    text: str,
    intent: str,
    decision: str,
) -> None:
    core, dialogue = lost_booking
    dialogue.reports[text] = {"trial_intent": intent, "trial_quote": text}
    with app(core, dialogue) as api:
        reply = send(api, "5", text)
        assert len(core.commands) == 1
        assert not core.saved and "?" not in reply
        assert not api.get(URL + "/5").json()["final_message_id"]
    assert db.execute(
        "SELECT trial_decision FROM agent.text_turns WHERE request_id='5'"
    ).fetchone() == (decision,)
    with app(core, dialogue) as api:
        assert send(api, "6", "/start") == reply
    assert core.lookups == [core.commands[0]["operation_id"]] * 2
    assert len(core.commands) == 1


def test_start_checks_missing_trial_without_booking(
    lost_booking: tuple[TrialAPI, Scheduling],
) -> None:
    core, dialogue = lost_booking
    with app(core, dialogue) as api:
        assert "?" in send(api, "5", "/start")
        assert not api.get(URL + "/5").json()["final_message_id"]
    assert core.lookups == [core.commands[0]["operation_id"]] * 2
    assert len(core.commands) == 1 and not core.saved


@pytest.mark.parametrize(
    ("choice", "local_time"), [(NEW_TIME, "20:30"), (EVENING, "19:00")]
)
def test_missing_trial_books_only_the_current_choice(
    lost_booking: tuple[TrialAPI, Scheduling], choice: str, local_time: str
) -> None:
    core, dialogue = lost_booking
    with app(core, dialogue) as api:
        reply = send(api, "5", choice)
        assert local_time in reply
        assert api.get(URL + "/5").json()["final_message_id"]
        assert send(api, "5", choice) == reply
    first, second = core.commands
    assert core.lookups == [first["operation_id"]] * 2
    if choice == NEW_TIME:
        assert second["operation_id"] != first["operation_id"]
        assert second["starts_at"] == "2030-01-03T17:30:00Z"
    else:
        assert second == first


def test_retry_with_lost_confirmation_remains_recoverable(
    lost_booking: tuple[TrialAPI, Scheduling],
) -> None:
    core, dialogue = lost_booking
    with app(core, dialogue) as api:
        core.loss = "after"
        assert "проверить" in send(api, "5", EVENING)
        assert not api.get(URL + "/5").json()["final_message_id"]
    core.loss = ""
    with app(core, dialogue) as api:
        assert "19:00" in send(api, "6", "/start")
        assert api.get(URL + "/6").json()["final_message_id"]
    assert core.commands == [core.commands[0]] * 2
    assert core.lookups == [core.commands[0]["operation_id"]] * 4


@pytest.mark.parametrize("recovery", ["/start", "нет, позже"])
def test_conflict_then_reconcile_original_operation_after_restart(
    db: psycopg.Connection,
    recovery: str,
) -> None:
    core, dialogue = TrialAPI("after"), Scheduling()
    with app(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", REQUEST)
        send(api, "3", CHOICE)
        assert "занято" in send(api, "4", EVENING)
        assert "проверить" in send(api, "5", NEW_TIME)
        assert not db.execute(
            "SELECT 1 FROM agent.messages WHERE workflow_instance_id IS NOT NULL"
        ).fetchall()
    first, second = core.commands
    assert first["operation_id"] != second["operation_id"]
    assert second["starts_at"] == "2030-01-03T17:30:00Z"
    assert db.execute(
        "SELECT trial_operation_id::text FROM agent.text_turns WHERE trial_outcome='pending'"
    ).fetchall() == [(second["operation_id"],)]
    core.loss = ""
    with app(core, dialogue) as api:
        assert "20:30" in send(api, "6", recovery)
        assert api.get(URL + "/6").json()["final_message_id"]
        core.saved["lesson"] = core.saved["lesson"] | {
            "starts_at": "2030-01-03T18:00:00Z"
        }
        assert "21:00" in send(api, "7", "/start")
    assert core.lookups == [second["operation_id"]] * 2
    assert core.commands == [first, second]
    assert len(core.writes) == 1


def test_full_request_with_goal_reuses_its_execution() -> None:
    core, dialogue = TrialAPI(), Scheduling()
    with app(core, dialogue) as api:
        assert "19:00" in send(api, "1", COMBINED)
        assert api.get(URL + "/1").json()["final_message_id"]
    assert core.calls == ["register", "write", "release"]
    assert len(core.commands) == 1


def test_tomorrow_survives_midnight_and_restart() -> None:
    core, dialogue = TrialAPI(), Scheduling()
    dialogue.now = datetime(2030, 1, 1, 20, 59, tzinfo=UTC)
    with app(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", REQUEST)
        assert "утро или вечер" in send(api, "3", CHOICE)
        assert not core.commands

    dialogue = Scheduling()
    dialogue.now = datetime(2030, 1, 1, 21, 1, tzinfo=UTC)
    with app(core, dialogue) as api:
        reply = send(api, "4", EVENING)
    (command,) = core.commands
    assert command["starts_at"] == "2030-01-02T16:00:00Z"
    assert command["timezone"] == "Europe/Moscow"
    assert "02.01.2030 в 19:00 (Europe/Moscow)" in reply


@pytest.mark.parametrize(
    ("clock", "period", "quote", "expected"),
    [
        ("7", "pm", "7", None),
        ("7", "pm", "Москве", None),
        ("07:00", "pm", "07:00", None),
        ("19:00", "am", "19:00", None),
        ("19:00", "pm", "19:00", "19:00"),
        ("19:30", "pm", "19:30", "19:30"),
        ("07:00", None, None, "07:00"),
    ],
)
def test_inferred_period_cannot_shift_a_quoted_clock(
    clock: str, period: str | None, quote: str | None, expected: str | None
) -> None:
    core, dialogue = TrialAPI(), Scheduling()
    text = f"завтра в {clock} по Москве"
    dialogue.choices[text] = {
        **AGREED,
        "clock": clock,
        "period": period,
        "period_quote": quote,
    }
    with app(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", REQUEST)
        reply = send(api, "3", text, acknowledge=False)
        final_id = api.get(URL + "/3").json()["final_message_id"]
    if expected is None:
        assert "?" in reply and not final_id
        assert not core.commands
    else:
        assert final_id and f"{expected} (Europe/Moscow)" in reply
        (command,) = core.commands
        assert (
            command["starts_at"]
            == {
                "07:00": "2030-01-03T04:00:00Z",
                "19:00": "2030-01-03T16:00:00Z",
                "19:30": "2030-01-03T16:30:00Z",
            }[expected]
        )
