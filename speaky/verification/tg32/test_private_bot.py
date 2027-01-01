import unittest
from unittest.mock import AsyncMock

from verification.tg32.integration import Bridge
from verification.tg32.private_bot import serve


class PrivateBot(unittest.IsolatedAsyncioTestCase):
    async def test_restart_keeps_owner_progress_until_new(self):
        messages = [
            (1, "/start"),
            (1, "Для работы"),
            (2, "/new"),
            (2, "/start"),
            (1, "/start"),
            (1, "/new"),
            (1, "/stop"),
        ]
        updates = [
            dict(
                update_id=i, message=dict(chat=dict(type="private", id=user), text=text)
            )
            for i, (user, text) in enumerate(messages)
        ]

        async def api(method, **params):
            if method == "getUpdates":
                return updates[params["offset"] :][:1]

        lab = AsyncMock()
        lab.register.side_effect = ["s1", "s2"]
        lab.turn.return_value = {"messages": []}
        await serve(lab, None, Bridge("test"), api, owner=1)
        self.assertEqual(
            [call.args[:2] for call in lab.turn.await_args_list],
            [
                ("s1", "/start"),
                ("s1", "Для работы"),
                ("s1", "/start"),
                ("s2", "/start"),
            ],
        )
