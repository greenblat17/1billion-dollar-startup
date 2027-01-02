"""Cross-request invariants of the TG-35 examples. Both OpenAPI runners check each exchange."""

import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

EXAMPLES = json.loads((Path(__file__).parent / "voice/cases.json").read_text())
CASES = {case["name"]: case for case in EXAMPLES}


def request(name):
    return CASES[name]["body"]


def response(name):
    return CASES[name]["response"]


def binding(value):
    return value["voice_session_id"], value["connection_epoch"]


class VoiceContract(unittest.TestCase):
    def test_scope_and_order(self):
        self.assertEqual(len(CASES), len(EXAMPLES))
        order = [
            "snapshot",
            "prepare",
            "join",
            "client-ready",
            "agent-ready",
            "permit",
            "start",
            "active",
            "loss",
            "reset",
            "recovering",
            "prepare-resume",
            "resume",
            "agent-restored",
            "client-restored",
            "continue",
            "end",
            "stop",
            "result",
            "terminal",
            "history",
            "history-next",
        ]
        self.assertEqual([name for name in CASES if name in order], order)
        lesson = response("snapshot")["lesson_id"]
        owner = request("prepare")["student_id"]
        session = response("prepare")["voice_session_id"]
        for name, case in CASES.items():
            with self.subTest(name=name):
                path = case["path"]
                headers = case["headers"]
                if "/lessons/" in path:
                    self.assertEqual(path.split("/lessons/")[1].split("/")[0], lesson)
                if "/voice-sessions/" in path:
                    self.assertEqual(
                        path.split("/voice-sessions/")[1].split("/")[0], session
                    )
                if path.startswith("/internal/"):
                    self.assertEqual(headers["X-Student-ID"], owner)
                elif name.startswith("foreign-"):
                    self.assertNotEqual(
                        headers["X-Telegram-Init-Data"], "test-" + owner
                    )
                    self.assertEqual(case["status"], 404)
                    self.assertEqual(response(name)["code"], "LESSON_NOT_FOUND")
                elif name != "missing-init-data":
                    self.assertEqual(headers["X-Telegram-Init-Data"], "test-" + owner)
                if case["status"] < 300:
                    for part in [
                        case.get("body", {}),
                        response(name),
                        response(name).get("lesson", {}),
                    ]:
                        self.assertEqual(part.get("lesson_id", lesson), lesson)
                        self.assertEqual(part.get("student_id", owner), owner)
                    if "operation_id" in response(name):
                        self.assertEqual(
                            request(name)["operation_id"],
                            response(name)["operation_id"],
                        )

    def test_replays_and_conflicts(self):
        for name in ["join", "loss", "start", "end", "result"]:
            replay = CASES[name + "-replay"]
            for field in ["path", "headers", "body", "status", "response"]:
                self.assertEqual(replay[field], CASES[name][field], name)
        for name in ["join", "end"]:
            conflict = CASES[name + "-conflict"]
            self.assertEqual(conflict["headers"], CASES[name]["headers"])
            self.assertNotEqual(conflict["body"], request(name))
            self.assertEqual(conflict["status"], 409)
            self.assertEqual(conflict["response"]["code"], "IDEMPOTENCY_CONFLICT")

    def test_barrier_and_resume(self):
        for intent, prepare, client, agent, control in [
            ("join", "prepare", "client-ready", "agent-ready", "permit"),
            (
                "resume",
                "prepare-resume",
                "client-restored",
                "agent-restored",
                "continue",
            ),
        ]:
            reservation = response(prepare)
            pair = binding(reservation)
            self.assertEqual(request(intent)["intent"], intent)
            self.assertEqual(request(prepare)["intent"], intent)
            self.assertEqual(request(prepare)["request_id"], reservation["request_id"])
            self.assertEqual(request(prepare)["connection_epoch"], pair[1])
            self.assertEqual(
                reservation["conversation_id"], response("prepare")["conversation_id"]
            )
            self.assertEqual(
                reservation["workflow_instance_id"],
                response("prepare")["workflow_instance_id"],
            )
            self.assertEqual(reservation["room_name"], "speaky_" + pair[0])
            self.assertEqual(
                response(intent)["connection"]["room_name"], reservation["room_name"]
            )
            for part in [
                response(intent),
                response(intent)["lesson"]["voice_session"],
                request(client),
                request(agent),
                response(client)["voice_session"],
            ]:
                self.assertEqual(binding(part), pair)
            self.assertTrue(request(client)["ready"] and request(agent)["ready"])
            self.assertEqual(request(agent)["execution"]["execution_id"], pair[0])
            self.assertEqual(request(control)["connection_epoch"], pair[1])
        self.assertFalse(response("client-ready")["voice_session"]["agent_ready"])
        self.assertIsNone(response("join")["lesson"]["started_at"])
        self.assertIsNone(response("client-ready")["started_at"])
        self.assertEqual(response("one-sided-start")["error"]["code"], "NOT_READY")
        self.assertEqual(response("stale-worker")["error"]["code"], "FORBIDDEN")
        self.assertEqual(request("permit")["action"], "permit_start")
        self.assertEqual(binding(request("start")), binding(response("join")))
        self.assertEqual(binding(response("start")), binding(request("start")))
        self.assertEqual(
            request("start")["execution"], request("agent-ready")["execution"]
        )
        self.assertEqual(
            request("start")["conversation_id"], response("prepare")["conversation_id"]
        )
        self.assertEqual(response("active")["timer"], response("session")["timer"])
        self.assertEqual(request("continue")["action"], "permit_resume")
        for name in [
            "active",
            "loss",
            "recovering",
            "resume",
            "client-restored",
            "terminal",
        ]:
            self.assertEqual(
                response(name).get("lesson", response(name))["started_at"],
                response("start")["started_at"],
            )

    def test_loss_invalidates_once_and_preserves_elapsed(self):
        for name in ["muted", "active"]:
            snap = response(name)
            self.assertTrue(snap["timer"]["running"])
            self.assertIsNone(snap["voice_session"]["recovery_deadline"])
            self.assertEqual(binding(snap["voice_session"]), binding(request("loss")))
        self.assertFalse(request("loss")["ready"])
        self.assertEqual(request("loss"), request("stale-loss"))
        self.assertEqual(
            request("agent-ready")["connection_epoch"],
            request("stale-agent")["connection_epoch"],
        )
        self.assertEqual(
            response("stale-agent")["error"]["code"], "STALE_VOICE_SESSION"
        )
        self.assertEqual(response("stale-loss")["code"], "STALE_VOICE_SESSION")
        loss = response("loss")
        revoked = request("loss")["connection_epoch"]
        deadline = request("reset")["recovery_deadline"]
        self.assertEqual(
            datetime.fromisoformat(deadline)
            - datetime.fromisoformat(loss["server_time"]),
            timedelta(seconds=60),
        )
        self.assertEqual(request("reset")["connection_epoch"], revoked + 1)
        self.assertEqual(loss["voice_session"]["connection_epoch"], revoked + 1)
        self.assertEqual(loss["voice_session"], response("recovering")["voice_session"])
        self.assertTrue(response("recovering")["availability"]["can_resume"])
        self.assertGreater(response("resume")["connection_epoch"], revoked + 1)
        for snap in [loss, response("recovering"), response("resume")["lesson"]]:
            self.assertFalse(snap["voice_session"]["agent_ready"])
            self.assertFalse(snap["voice_session"]["client_ready"])
            self.assertEqual(snap["voice_session"]["recovery_deadline"], deadline)
            self.assertFalse(snap["timer"]["running"])
            self.assertEqual(
                snap["timer"]["elapsed_ms"], response("active")["timer"]["elapsed_ms"]
            )
        self.assertEqual(request("timeout-stop")["reason"], "reconnect_timeout")
        self.assertEqual(
            response("timeout-terminal")["completion"]["ended_at"], deadline
        )
        self.assertEqual(response("timeout-terminal")["status"], "interrupted")

    def test_stop_is_lesson_scoped(self):
        pending = response("reload")
        self.assertEqual(CASES["end"]["status"], 202)
        self.assertEqual(response("end")["lesson"], pending)
        self.assertEqual(
            response("end")["stop_intent_id"], pending["stop_intent"]["id"]
        )
        self.assertEqual(request("stop")["operation_id"], pending["stop_intent"]["id"])
        self.assertNotEqual(
            request("end")["voice_session_id"],
            pending["voice_session"]["voice_session_id"],
        )
        self.assertFalse(
            pending["availability"]["can_resume"] or pending["availability"]["can_join"]
        )
        for name in ["late-ready", "late-resume", "late-start"]:
            self.assertEqual(CASES[name]["status"], 409)
            self.assertEqual(
                response(name).get("error", response(name))["code"], "LESSON_ENDING"
            )
        result = request("result")
        self.assertEqual(
            result["voice_session_id"], pending["voice_session"]["voice_session_id"]
        )
        self.assertEqual(result["result_id"], response("result")["result_id"])
        self.assertEqual(result["termination_reason"], "user_end")
        self.assertFalse(result["required_stages_completed"])
        self.assertEqual(response("terminal")["status"], "ended_early")
        self.assertEqual(
            response("terminal")["completion"]["duration_seconds"],
            result["duration_seconds"],
        )
        self.assertEqual(response("terminal-end"), response("terminal"))
        self.assertIsNone(response("cancel-before-start")["lesson"]["started_at"])
        self.assertIsNone(response("cancelled")["started_at"])
        self.assertEqual(response("cancelled")["status"], "cancelled")

    def test_immutable_source(self):
        result = request("result")
        conversation = result["conversation_id"]
        self.assertEqual(conversation, response("prepare")["conversation_id"])
        cutoff = result["transcript_to_sequence_no"]
        cursor = 0
        messages = {}
        for name in ["history", "history-next"]:
            url = urlsplit(CASES[name]["path"])
            self.assertTrue(url.path.endswith(f"/conversations/{conversation}/history"))
            self.assertEqual(
                parse_qs(url.query),
                {"after_sequence_no": [str(cursor)], "to_sequence_no": [str(cutoff)]},
            )
            page = response(name)
            self.assertEqual(page["conversation_id"], conversation)
            self.assertEqual(page["transcript_complete"], result["transcript_complete"])
            self.assertEqual(page["to_sequence_no"], cutoff)
            self.assertEqual(page["has_more"], name == "history")
            for msg in page["messages"]:
                self.assertNotIn(msg["message_id"], messages)
                self.assertEqual(msg["conversation_id"], conversation)
                self.assertGreater(msg["sequence_no"], cursor)
                cursor = msg["sequence_no"]
                self.assertLessEqual(cursor, cutoff)
                messages[msg["message_id"]] = msg
        self.assertEqual(cursor, cutoff)
        self.assertEqual(
            messages["m2"]["fluency_evidence"],
            dict(kind="unknown", source="vad", reason="unreliable"),
        )
        self.assertEqual(messages["m5"]["sequence_no"], 5)
        self.assertEqual(messages["m5"]["occurred_at"], "2030-01-02T10:00:13Z")
        self.assertEqual(
            messages["m5"]["fluency_evidence"],
            dict(
                kind="reliable_timings",
                source="audio_alignment",
                speech_ms=1320,
                pauses_ms=[210, 115],
            ),
        )
        self.assertEqual(messages["m8"]["fluency_evidence"]["audio_ref"], "audio_m8")
        for name in ["invented-pauses", "text-timings", "public-audio", "unbound"]:
            self.assertEqual(CASES[name]["invalid"], "response")
