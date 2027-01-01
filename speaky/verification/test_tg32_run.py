import json
import subprocess
import unittest
from unittest.mock import patch

from verification.tg32.run import generate


class CliTest(unittest.TestCase):
    def test_cli_disables_shell_and_both_exec_backends(self):
        events = [
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Привет!"}},
            {"type": "turn.completed", "usage": {}},
        ]
        output = "\n".join(json.dumps(event) for event in events)
        with patch("verification.tg32.run.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout=output)
            reply, _ = generate("gpt-6.2-sol", "Саша", [])
        self.assertEqual(reply, "Привет!")
        (command,) = run.call_args.args
        disabled = {command[i + 1] for i, flag in enumerate(command) if flag == "--disable"}
        self.assertTrue({"shell_tool", "unified_exec", "incremental_exec_tools"} <= disabled)
        self.assertEqual(command[command.index("--model") + 1], "gpt-6.2-sol")

    def test_unexpected_exec_rejects_even_a_completed_turn(self):
        events = [
            {"type": "item.completed", "item": {"type": "tool_call", "name": "exec"}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Привет!"}},
            {"type": "turn.completed", "usage": {}},
        ]
        output = "\n".join(json.dumps(event) for event in events)
        with patch("verification.tg32.run.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout=output)
            with self.assertRaisesRegex(RuntimeError, "exec"):
                generate("gpt-6.2-sol", "Саша", [])
