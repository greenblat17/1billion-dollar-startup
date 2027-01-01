"""No external calls or live credentials."""

import unittest
from unittest.mock import patch

from live import check_bot


class LivePreflight(unittest.TestCase):
    @patch("live.telegram")
    def test_wrong_id_never_reaches_telegram(self, telegram):
        for token in ("12:unused", "11:bad/token", "11:", "11:bad\ntoken"):
            with self.assertRaises(ValueError):
                check_bot(token, 11)
        telegram.assert_not_called()

    @patch("live.telegram")
    def test_idle_dedicated_bot_only(self, telegram):
        for info in ({"url": "active"}, {"url": "", "pending_update_count": 1}, {}):
            telegram.side_effect = [{"id": 11}, info]
            with self.assertRaises(ValueError):
                check_bot("11:unused", 11)
        telegram.side_effect = [{"id": 11}, {"url": "", "pending_update_count": 0}]
        check_bot("11:unused", 11)
