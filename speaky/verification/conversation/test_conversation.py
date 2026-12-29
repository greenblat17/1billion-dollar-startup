import json
import unittest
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
