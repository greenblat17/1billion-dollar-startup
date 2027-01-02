import asyncio
import json
from unittest.mock import AsyncMock

import httpx2
import pytest
from livekit.agents import APIConnectionError
from pydantic import SecretStr

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.ids import MessageID, UpdateID
from speaky_agent.domain.onboarding import Stage
from speaky_agent.domain.profile import Profile, StudentContext
from speaky_agent.domain.turn import Batch, Message, Reply
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.presentation.telegram import telegram_messages
from speaky_agent.runtimes.livekit.session import LiveKit

from ..provider import Provider


def test_real_livekit_session_with_synthetic_provider() -> None:
    transport = Provider()
    adapter = LiveKit(OpenRouter(SecretStr("synthetic"), "synthetic", 5, 0, transport))
    incoming = Batch(
        messages=(
            Message(
                update_id=UpdateID("1"), message_id=MessageID("2"), text="latest input"
            ),
        ),
    )
    outputs = asyncio.run(
        asyncio.wait_for(
            adapter.generate(
                StudentContext(
                    Profile("B1", "travel"),
                    (HistoryItem("assistant", "accepted reply"),),
                ),
                incoming,
                AsyncMock(restore=AsyncMock(return_value=Stage.GOAL_KNOWN)),
            ),
            15,
        )
    )
    assert outputs == [Reply("new reply")]
    assert transport.closed
    (wire,) = transport.requests
    response = json.loads(wire)
    assert {t["function"]["name"] for t in response["tools"]} == {
        "save_goal",
        "record_profile",
    }
    assert not response.get("response_format")
    assert all(not m.get("tool_calls") for m in response["messages"])
    assert all(
        value in wire
        for value in (
            "B1",
            "travel",
            "accepted reply",
            "latest input",
            "Telegram принял",
            "Неизвестно, прочитал ли их ученик",
        )
    )


def test_real_session_closes_on_provider_failure() -> None:
    class FailingProvider(Provider):
        async def handle_async_request(
            self, request: httpx2.Request
        ) -> httpx2.Response:
            if request.method == "POST":
                raise httpx2.ConnectError("synthetic outage", request=request)
            return httpx2.Response(200)

    transport = FailingProvider()
    adapter = LiveKit(OpenRouter(SecretStr("synthetic"), "synthetic", 5, 0, transport))
    incoming = Batch(
        messages=(
            Message(
                update_id=UpdateID("1"), message_id=MessageID("2"), text="latest input"
            ),
        ),
    )
    with pytest.raises(APIConnectionError):
        asyncio.run(
            asyncio.wait_for(
                adapter.generate(
                    StudentContext(Profile(None, None), ()),
                    incoming,
                    AsyncMock(restore=AsyncMock(return_value=Stage.ASK_GOAL)),
                ),
                15,
            )
        )
    assert transport.closed


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 6, 9])
def test_only_blank_lines_split_messages(count: int) -> None:
    parts = [f"Мысль {i}. Ещё фраза? 😊\nВторая строка" for i in range(count)]
    draft = "\r\n" + "\r\n \t\r\n\r\n".join(parts) + "\n\n"
    assert telegram_messages(draft) == [Reply(text) for text in parts]


@pytest.mark.parametrize(
    "text",
    [
        "Скажи: «Can you help?» — «Простите. Поможете?»",
        "Сначала поговорим.\n\nДавай попробуем?",
        "Тебе так удобнее? Например, “Could you repeat that?”",
        "Привет) Давай попробуем на пробном? Минут двадцать.",
        "Когда тебе удобно: укажи дату, точное время и часовой пояс.",
        "Я не оцениваю уровень в чате.\nА где тебе пригодится английский?",
        '{"name":"save_goal","arguments":{"category":"study"}}',
    ],
)
def test_natural_text_is_not_interpreted_as_a_command_or_classified(text: str) -> None:
    assert telegram_messages(text) == [Reply(part) for part in text.split("\n\n")]
