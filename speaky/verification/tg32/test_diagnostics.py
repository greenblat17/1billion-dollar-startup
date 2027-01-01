"""Run from speaky with agent/.venv/bin/python -m unittest verification.tg32.test_diagnostics."""

import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import httpx2

from verification.tg32.diagnostics import recording
from verification.tg32.integration import Bridge


def request(prompt, *history, tools=False):
    data = {"messages": [{"role": "system", "content": prompt}, *history]}
    if tools:
        data.update(
            tools=[{"function": {"name": "schedule_trial_lesson"}}],
            parallel_tool_calls=False,
        )
    return httpx2.Request(
        "POST", "https://local/", json=data, headers={"Authorization": "Bearer PRIVATE"}
    )


class Diagnostics(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.enterContext(redirect_stderr(StringIO()))
        self.out = root / "case.jsonl"
        self.directory = root / "case.jsonl.trace"

    def read(self):
        return [
            json.loads(line)
            for line in (self.directory / "events.jsonl").read_text().splitlines()
        ]

    async def test_cli_matches_process_and_core_omits_headers(self):
        def run(command, **kwargs):
            path = next(x for x in command if x.startswith("model_instructions_file="))
            actual = Path(json.loads(path.split("=", 1)[1])).read_text()
            event = self.read()[-1]
            self.assertTrue(event["sent"])
            self.assertEqual(event["stdin"], kwargs["input"])
            self.assertEqual(event["system"], actual)
            self.assertIn("история", actual)
            return subprocess.CompletedProcess(
                command,
                0,
                '{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}\n'
                '{"type":"turn.completed"}',
            )

        with (
            recording(self.out) as trace,
            patch("verification.tg32.run.subprocess.run", run),
        ):
            trace.begin("family", 1, "<script>", "test")
            req = request("инструкции", dict(role="user", content="привет"))
            await Bridge("test", trace=trace).handle_async_request(req)
            core = httpx2.Request(
                "GET",
                "https://local/profile?key=PRIVATE",
                headers={"Authorization": "Bearer PRIVATE"},
            )
            await trace.request(core)
            await trace.response(
                httpx2.Response(200, request=core, json={"profile": {}})
            )
        self.assertEqual(self.read()[-2]["body"], {"profile": {}})
        html = (self.directory / "report.html").read_text()
        self.assertNotIn("<script>", html)
        self.assertNotIn("PRIVATE", html + self.log.getvalue() + str(self.read()))

    async def test_replay_diff_and_failure_are_flushed(self):
        with self.assertRaises(AssertionError), recording(self.out) as trace:
            trace.begin("family", 2, "да", "test")
            bridge = Bridge("test", trace=trace, offline=True)
            bridge.replay = [
                dict(
                    kind="model",
                    output='{"name":"schedule_trial_lesson","arguments":{}}',
                )
            ]
            await bridge.handle_async_request(request("book", tools=True))
            result = dict(role="tool", tool_call_id="call-1", content="confirmed")
            await bridge.handle_async_request(request("reply", result))
        events = self.read()
        self.assertEqual(
            [e["event"] for e in events[-5:]],
            ["tool.result", "cli", "replay.error", "bridge.error", "run.error"],
        )
        self.assertFalse(any(e["sent"] for e in events if e["event"] == "cli"))
        self.assertIn("[family/2/2] bridge.error", self.log.getvalue())
        html = (self.directory / "report.html").read_text()
        for text in ("-book", "+reply", "→ []", "confirmed"):
            self.assertIn(text, html)

    async def test_process_error_does_not_dump_stderr(self):
        failure = subprocess.CompletedProcess([], 1, "", "PRIVATE")
        with (
            self.assertRaisesRegex(RuntimeError, "Codex CLI failed"),
            recording(self.out) as trace,
            patch("verification.tg32.run.subprocess.run", return_value=failure),
        ):
            await Bridge("test", trace=trace).handle_async_request(request("hello"))
        self.assertNotIn("PRIVATE", str(self.read()) + self.log.getvalue())
