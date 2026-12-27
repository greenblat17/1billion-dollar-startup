import asyncio
import json

import httpx2
import pytest
from livekit.agents import APIConnectionError
from pydantic import SecretStr

from speaky_agent.infrastructure.models import OpenRouter
from speaky_agent.runtimes.livekit import LiveKit
from speaky_agent.runtimes.text import Batch, HistoryItem, Message, Profile


class Provider(httpx2.AsyncBaseTransport):
    def __init__(self, ending: str = "stop") -> None:
        self.ending = ending
        self.requests: list[str] = []
        self.closed = False

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.method != "POST":
            return httpx2.Response(200)
        self.requests.append((await request.aread()).decode())
        events = [
            {
                "id": "chatcmpl-test",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "synthetic",
                "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
            }
            for delta, reason in [
                ({"role": "assistant", "content": "new reply"}, None),
                ({}, self.ending),
            ]
        ]
        data = f"data: {json.dumps(events[0])}\n\n"
        if self.ending == "provider_error":
            data += 'data: {"error":{"message":"provider failed","code":500}}\n\n'
        elif self.ending != "eof":
            data += f"data: {json.dumps(events[1])}\n\n"
        if self.ending != "eof":
            data += "data: [DONE]\n\n"
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=data,
        )

    async def aclose(self) -> None:
        self.closed = True


def test_real_livekit_session_with_synthetic_provider() -> None:
    transport = Provider()
    adapter = LiveKit(OpenRouter(SecretStr("synthetic"), "synthetic", 5, 0, transport))
    incoming = Batch(
        type="batch",
        messages=(Message(update_id="1", message_id="2", text="latest input"),),
    )
    outputs = asyncio.run(
        asyncio.wait_for(
            adapter.generate(
                Profile("B1", "travel"),
                [HistoryItem("assistant", "old draft")],
                incoming,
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
            "old draft",
            "latest input",
            "Delivery is unconfirmed",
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
        type="batch",
        messages=(Message(update_id="1", message_id="2", text="latest input"),),
    )
    with pytest.raises(APIConnectionError):
        asyncio.run(
            asyncio.wait_for(adapter.generate(Profile(None, None), [], incoming), 15)
        )
    assert transport.closed
