import asyncio
from unittest.mock import AsyncMock

import httpx2
import pytest
from livekit.agents import APIConnectionError
from pydantic import SecretStr

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.ids import MessageID, UpdateID
from speaky_agent.domain.onboarding import Stage
from speaky_agent.domain.profile import Profile, StudentContext
from speaky_agent.domain.turn import Batch, Message
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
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
    assert outputs == ["new reply"]
    assert transport.closed
    assert len(transport.requests) == 1
    assert all(
        value in transport.requests[0]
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
