"""Private Telegram harness for TG-32. Use a dedicated test bot only."""

import asyncio
import contextlib
import getpass
import io
import logging

import httpx2
from verification.conversation.fixture import sandbox
from verification.tg32.integration import Bridge, LiveKit, OpenRouter, SecretStr
from verification.tg32.pacing import paced_sender


async def serve(lab, model, bridge, api, owner: int):
    async def send(text: str) -> str:
        message = await api("sendMessage", chat_id=owner, text=text)
        return str(message["message_id"])

    async def typing():
        await api("sendChatAction", chat_id=owner, action="typing")

    student = None
    offset = 0
    while True:
        updates = await api("getUpdates", offset=offset, timeout=20, limit=1)
        for update in updates:
            offset = update["update_id"] + 1
            message = update.get("message", {})
            chat = message.get("chat", {})
            text = message.get("text")
            if not text or chat.get("type") != "private" or chat.get("id") != owner:
                continue
            if text == "/stop":
                await api("getUpdates", offset=offset, timeout=0, limit=1)
                return
            if student is None or text in ("/start", "/new"):
                student = await lab.register()
                text = "/start"
            try:
                with contextlib.suppress(httpx2.HTTPError, RuntimeError):
                    await typing()
                with contextlib.redirect_stdout(io.StringIO()):
                    result = await lab.turn(
                        student, text, model, deliver=paced_sender(send, typing)
                    )
                print("Sent", len(result["messages"]), flush=True)
            finally:
                bridge.calls.clear()


async def main():
    owner = int(input("Private Telegram chat ID: "))
    token = getpass.getpass("Dedicated test bot token: ").strip()
    logging.disable(logging.CRITICAL)
    async with httpx2.AsyncClient(trust_env=False, timeout=32) as client:

        async def api(method, **data):
            response = await client.post(
                f"https://api.telegram.org/bot{token}/{method}", json=data
            )
            if response.status_code != 200:
                raise RuntimeError(f"{method} returned {response.status_code}")
            return response.json()["result"]

        bot = await api("getMe")
        info = await api("getWebhookInfo")
        if info["url"] or info["pending_update_count"]:
            raise RuntimeError(
                "Use an idle test bot without a webhook or queued updates"
            )
        name = "gpt-6.2-sol"
        bridge = Bridge(name)
        model = LiveKit(OpenRouter(SecretStr("local-bridge"), bridge.transport_model, 90, 0, bridge))
        async with sandbox() as lab:
            print("Ready @" + bot["username"], flush=True)
            await serve(lab, model, bridge, api, owner)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as error:
        raise SystemExit("Test bot stopped: " + type(error).__name__) from None
