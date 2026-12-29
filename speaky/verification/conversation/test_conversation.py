import json
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from . import judge
from .checks import violations
from .compare import fingerprint, match, score
from .judge import HERE, evaluate, validate


class Suite(unittest.TestCase):
    def test_scopes(self):
        anchors = json.loads((HERE / "anchors.json").read_text())
        dev = json.loads((HERE / "dev.json").read_text())
        self.assertEqual(len({case["id"] for case in anchors}), 8)
        inputs = {text for case in dev for text in case["student"]}
        for case in anchors:
            self.assertTrue(inputs.isdisjoint(case["student"]))
            self.assertTrue(case["why"] and case["alternative"])
            self.assertGreaterEqual(len(case["student"]), 3)
            for strong, weak, _ in zip(
                case["strong"], case["weak"], case["student"], strict=True
            ):
                self.assertTrue(strong.strip() and weak.strip())
                self.assertLessEqual(strong.count("?"), 1)

    def test_invalid_verdict_or_timeout_never_passes(self):
        for bad in (
            [True, 1, "да"],
            [3, 1, "нет"],
            [1, 2, "нет такого хода"],
            [2, 1, ""],
        ):
            with self.assertRaises(ValueError):
                validate({"A": [bad] * 9, "B": [bad] * 9}, 1)
        with (
            patch("urllib.request.urlopen", side_effect=TimeoutError),
            patch.object(
                judge,
                "key",
                return_value="unused",
            ),
        ):
            self.assertEqual(
                evaluate(["а"], ["б"], ["в"], False)["error"], "TimeoutError"
            )

    def test_detects_regression_and_refuses_incomplete_evidence(self):
        case = dict(
            id="probe",
            student=["Для работы"],
            category="work",
            level=None,
            trial="open",
        )
        turn = dict(
            reply="В каких ситуациях?",
            profile=dict(goal_category="work", self_reported_cefr=None),
            trial="intro",
            lesson=False,
        )
        row = dict(case=case, repeat=0, dataset="v1", turns=[turn])
        pairs = list(match([row], [row]))
        votes = [
            dict(
                id="probe",
                repeat=0,
                reverse=order,
                pair=fingerprint(row, row),
                left=[[1, 1, "нейтрально"]] * 9,
                right=[[2, 1, "по делу"]] * 9,
            )
            for order in [False, True]
        ]
        self.assertFalse(score(pairs, votes, False)["failed"])
        with self.assertRaises(ValueError):
            score(pairs, votes, True)
        with self.assertRaises(ValueError):
            score(pairs, votes * 2, False)
        with self.assertRaises(ValueError):
            score(pairs, votes[:1], False)
        with self.assertRaises(ValueError):
            score(pairs, [dict(votes[0], pair="other"), votes[1]], False)
        votes[0]["right"][0] = [0, 1, "допрос"]
        result = score(pairs, votes, False)
        self.assertIn("natural", result["failed"])
        self.assertTrue(result["flips"])
        self.assertIn(
            "unexpected booking or consent 1",
            violations(case, [dict(turn, lesson=True)]),
        )
        self.assertIn(
            "multiple questions 1",
            violations(case, [dict(turn, reply="Опыт? Уровень?")]),
        )

        self.assertIn(
            "missing trial duration 1",
            violations(
                dict(case, duration_at=1), [dict(turn, reply="Около 45 минут.")]
            ),
        )
        self.assertIn(
            "missing delivered offer 1",
            violations(dict(case, offer_at=1), [dict(turn, asked=["trial"])]),
        )

    def test_booking_live_and_saved_use_the_same_clock(self):
        case = dict(
            student=["завтра в 7 вечера по Москве"],
            category="travel",
            level=None,
            trial="consented",
            consent_from=1,
            lesson_from=1,
            clock="19:00",
            zone="Europe/Moscow",
        )
        start = datetime(2030, 1, 3, 16, tzinfo=UTC)
        for when in (start, start.isoformat()):
            schedule = dict(starts_at=when, timezone=case["zone"], duration_minutes=20)
            turn = dict(
                profile=dict(goal_category="travel", self_reported_cefr=None),
                lesson=True,
                booking=dict(schedule=schedule),
                started="2030-01-01T22:30:00+00:00",
                trial="consented",
                reply="Записала на 19:00",
            )
            self.assertEqual(violations(case, [turn]), [])
            self.assertEqual(
                violations(dict(case, clock="07:00"), [turn]), ["wrong appointment 1"]
            )
