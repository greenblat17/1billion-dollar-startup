import unittest
from unittest.mock import patch

from verification.tg32.pacing import paced_sender


class PacingTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_wait_between_messages_of_one_turn(self):
        events = []

        async def send(text):
            events.append(text)
            return str(len(events))

        async def typing():
            events.append("typing")
            raise RuntimeError("Telegram unavailable for typing")

        async def pause(seconds):
            events.append(seconds)

        with patch("verification.tg32.pacing.asyncio.sleep", pause):
            deliver = paced_sender(send, typing)
            self.assertEqual(await deliver("first"), "1")
            await deliver("x" * 65)
            await deliver("y" * 300)
            await paced_sender(send, typing)("next turn")

        self.assertEqual(
            events,
            ["first", "typing", 1.8, "x" * 65, "typing", 3.0, "y" * 300, "next turn"],
        )
