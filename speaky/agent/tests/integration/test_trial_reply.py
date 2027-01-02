import asyncio
import json

import httpx2
import pytest

from speaky_agent.domain.ids import StudentID
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.history import PostgresHistoryRepository

from .helpers import URL
from .onboarding import application, send
from .scheduling import COMBINED, Scheduling, TrialAPI

pytestmark = pytest.mark.usefixtures("text_env", "db")


def test_final_reply_uses_current_lesson_and_survives_replay(database: str) -> None:
    when = "04.01.2030 в 03:15 (Asia/Tokyo)"
    generated = f"Договорились, записала тебя на пробный! Встречаемся {when} 😊"

    class UpdatedLesson(TrialAPI):
        def __call__(self, request: httpx2.Request) -> httpx2.Response:
            if request.method == "GET" and request.url.path.endswith("/trial"):
                self.saved["lesson"].update(
                    starts_at="2030-01-03T18:15:00Z", timezone="Asia/Tokyo"
                )
            return super().__call__(request)

    class Sasha(Scheduling):
        def reply(self, text: str) -> httpx2.Response:
            return super().reply(generated)

    core, dialogue = UpdatedLesson(), Sasha()
    with application(core, dialogue) as api:
        assert send(api, "1", COMBINED, acknowledge=False) == generated
        final = api.get(URL + "/1").json()
        (message,) = final["messages"]
        assert final["final_message_id"] == message["message_id"]
        assert final["trial_lesson_id"] == core.saved["lesson"]["lesson_id"]
    with application(core, dialogue) as api:
        assert send(api, "1", COMBINED) == generated
        assert api.get(URL + "/1").json() == final
    assert len(core.commands) == 1
    _, booking, continuation = dialogue.requests
    assert "Вызови" in booking["messages"][0]["content"]
    assert "Вызови" not in continuation["messages"][0]["content"]
    assert not continuation.get("tools")
    call, result = continuation["messages"][-2:]
    assert result["role"] == "tool"
    assert result["tool_call_id"] == call["tool_calls"][0]["id"]
    fact = json.loads(result["content"])
    assert fact["code"] == "CONFIRMED" and when in fact["data"]["message"]
    assert generated != fact["data"]["message"]
    repository = PostgresHistoryRepository(Database(database, 5))
    history, _, _ = asyncio.run(repository.history(StudentID("A")))
    user, assistant = history
    assert user.exchanges[-1].output == result["content"]
    assert assistant.text == generated


@pytest.mark.parametrize(
    ("loss", "draft", "reason"),
    [
        ("", "", "stop"),
        ("", "Не могу выполнить запись.", "stop"),
        ("", "Записала на 03.01.2030 в 19:00 (Europe/Minsk)", "stop"),
        ("", "Жду тебя 03.01.2030 в 19:00 (Europe/Moscow) и", "length"),
        ("after", "Записала на 03.01.2030 в 19:00 (Europe/Moscow)", "stop"),
        ("before_unavailable", "Записала тебя!", "stop"),
    ],
)
def test_unusable_continuation_keeps_the_tool_result(
    loss: str, draft: str, reason: str
) -> None:
    class Unreliable(Scheduling):
        def reply(self, text: str) -> httpx2.Response:
            return self.stream({"role": "assistant", "content": draft}, reason)

    core, dialogue = TrialAPI(loss), Unreliable()
    with application(core, dialogue) as api:
        text = send(api, "1", COMBINED)
        assert bool(api.get(URL + "/1").json()["final_message_id"]) == (not loss)
    assert len(core.commands) == 1
    _, _, continuation = dialogue.requests
    assert "Вызови" not in continuation["messages"][0]["content"]
    assert not continuation.get("tools")
    outcome = json.loads(continuation["messages"][-1]["content"])
    assert text == outcome["data"]["message"] != draft
