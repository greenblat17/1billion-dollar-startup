"""Telegram delivery for a single reply in the private TG-32 sandbox."""

import asyncio
from collections.abc import Awaitable, Callable

import httpx2


def paced_sender(
    send: Callable[[str], Awaitable[str]], typing: Callable[[], Awaitable[None]]
) -> Callable[[str], Awaitable[str]]:
    first = True

    async def deliver(text: str) -> str:
        nonlocal first
        if not first:
            try:
                await asyncio.wait_for(typing(), timeout=1)
            except (TimeoutError, httpx2.HTTPError, RuntimeError):
                # An unavailable typing indicator must not block delivery.
                pass
            await asyncio.sleep(min(3.0, 0.8 + len(text) / 65))
        first = False
        return await send(text)

    return deliver
