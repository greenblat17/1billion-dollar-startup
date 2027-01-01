import io
import json
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from . import judge
from .checks import violations
from .compare import check_final_inputs, fingerprint, match, score
from .judge import HERE, evaluate, validate
from .trace import collect_completion


class Suite(unittest.TestCase):
    def test_interruption_without_labels_is_flagged_for_review(self):
        case = dict(student=["Сколько длится?", "/start"], category="work", level=None,
                    trial="open", defer_at=1, resume_at=2)
        turn = dict(profile=dict(goal_category="work", self_reported_cefr=None),
                    trial="intro", lesson=False, reply="Около 20 минут.")
        self.assertEqual(violations(case, [turn, dict(turn, reply="Продолжим?")]), [
            "review conversation after interruption 1",
            "review conversation after interruption 2",
        ])

    def test_trace_distinguishes_raw_tool_arguments_from_stored_facts(self):
        entry = {}
        for parts in (
            [
                {
                    "index": 0,
                    "function": {"name": "record_profile", "arguments": '{"level":'},
                }
            ],
            [{"index": 1, "function": {"name": "save_goal", "arguments": "{}"}}],
            [{"index": 0, "function": {"arguments": '"B1"}'}}],
            None,
        ):
            collect_completion(
                entry,
                {"choices": [{"delta": {"tool_calls": parts, "reasoning": "ignored"}}]},
            )
        self.assertEqual(
            entry,
            {
                "tool_calls": {
                    "0:0": {"name": "record_profile", "arguments": '{"level":"B1"}'},
                    "0:1": {"name": "save_goal", "arguments": "{}"},
                }
            },
        )

    def test_trace_distinguishes_a_multi_question_draft_from_a_fallback(self):
        entry = {}
        for part in ["Что трудно?", " Хочешь на пробный?", None]:
            collect_completion(entry, {"choices": [{"delta": {"content": part}}]})
        self.assertEqual(entry, {"reply": "Что трудно? Хочешь на пробный?"})

    def test_detects_broken_delivered_answers_without_a_topic_keyword(self):
        case = dict(
            student=["Как это сказать?"], category="work", level=None, trial="open"
        )
        turn = dict(
            profile=dict(goal_category="work", self_reported_cefr=None),
            trial="intro",
            lesson=False,
        )
        for text in (
            "Можно так:",
            "Скажи: **“Could we start now?”",
            "Например, «Shall we begin?",
            "Можем вернуться к этому позже.",
        ):
            with self.subTest(text=text):
                self.assertIn(
                    "incomplete reply 1", violations(case, [dict(turn, reply=text)])
                )
        for text in (
            "Скажи: “Shall we go? It is late.”",
            "Можно сказать: «В другой раз».",
        ):
            self.assertEqual(violations(case, [dict(turn, reply=text)]), [])

    def test_offer_needs_both_a_proposal_and_a_useful_summary(self):
        case = dict(
            student=["Трудно спросить дорогу."],
            category="travel",
            level=None,
            trial="offered",
            offer_at=1,
            require_summary=True,
        )
        turn = dict(
            profile=dict(goal_category="travel", self_reported_cefr=None),
            trial="offered",
            asked=["trial"],
            lesson=False,
        )
        invitation = "Хочешь попробовать бесплатный пробный урок?"
        self.assertIn(
            "missing trial summary 1", violations(case, [dict(turn, reply=invitation)])
        )
        self.assertEqual(
            violations(
                case, [dict(turn, reply="Разберём, как спросить дорогу. " + invitation)]
            ),
            [],
        )
        leveled = dict(turn, profile=dict(turn["profile"], self_reported_cefr="B2"))
        summary = "Подстроюсь под B2.\n" + invitation
        self.assertIn(
            "missing trial summary 1",
            violations(case | {"level": "B2"}, [dict(leveled, reply=summary)]),
        )
        self.assertEqual(
            violations(
                case | {"level": "B2"},
                [dict(leveled, reply="Разберём, как спросить дорогу. " + summary)],
            ),
            [],
        )
        repeated = dict(turn, asked=["weakness"], trial="intro", reply="Что сложно?")
        self.assertIn("missing delivered offer 1", violations(case, [repeated]))

    def test_goal_and_later_evidence_are_not_interchangeable(self):
        case = dict(
            student=["Хочу улучшить аудирование", "Теряю нить лекции"],
            category="study",
            level=None,
            no_skills_before=2,
            required_skills=[["listening", "weakness"]],
            no_offer_before=2,
            trial="offered",
            offer_at=2,
        )
        profile = dict(
            goal_category="study", self_reported_cefr=None, self_reported_skills=[]
        )
        question = dict(
            profile=profile,
            reply="Что сейчас сложнее всего?",
            trial="intro",
            lesson=False,
        )
        skill = dict(
            skill="listening", assessment="weakness", description="Теряю нить лекции"
        )
        invitation = dict(
            profile=dict(profile, self_reported_skills=[skill]),
            reply="Разберём отрывок лекции. Хочешь на пробный?",
            asked=["trial"],
            trial="offered",
            lesson=False,
        )
        self.assertEqual(violations(case, [question, invitation]), [])
        self.assertEqual(
            violations(case, [invitation, invitation]),
            ["unexpected skill 1", "premature offer 1"],
        )
        self.assertEqual(
            violations(case, [question, dict(invitation, profile=profile)]),
            ["missing required skill"],
        )

    def test_a_quoted_example_in_a_pause_requires_review(self):
        case = dict(
            student=["Исправление", "Позже."],
            category="work",
            level="A2",
            trial="declined",
            must_continue_at=[1],
        )
        turn = dict(
            profile=dict(goal_category="work", self_reported_cefr="A2"),
            trial="stopped",
            lesson=False,
            asked=[],
        )
        end = dict(turn, trial="declined", reply="Хорошо, отложим.")
        for reply, issue in [
            ("Можно уточнить: “Has it been fixed yet?”", "review quoted example"),
            ("Можно уточнить: «Would you like a trial lesson?»", "pressure"),
            ("Можно уточнить: «Хочешь на пробный?»", "pressure"),
            ("Можем продолжить? «Позже»", "pressure"),
            ("Можно уточнить: «Where is it?» А когда удобно?", "pressure"),
        ]:
            with self.subTest(reply=reply):
                errors = violations(case, [dict(turn, reply=reply), end])
                self.assertIn("unexpected pause 1", errors)
                self.assertIn(issue + " 1", errors)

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
            "tool markup 1",
            violations(case, [dict(turn, reply="<｜DSML｜ calls>")]),
        )
        self.assertIn(
            "fallback after tool markup 1",
            violations(case, [dict(turn, reply="Не получилось сформулировать ответ.")]),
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

    def test_offer_uses_the_current_self_assessment_from_core(self):
        case = dict(
            student=["Уточню, у меня уже B1."],
            category="work",
            level="B1",
            trial="offered",
            offer_at=1,
        )
        turn = dict(
            reply="Возьмём фразы для В1. Хочешь на бесплатный пробный урок?",
            profile=dict(goal_category="work", self_reported_cefr="B1"),
            trial="offered",
            asked=["trial"],
            lesson=False,
        )
        self.assertEqual(violations(case, [turn]), [])
        for text in ("Хочешь на пробный урок?", "Начнём с A2. Хочешь на пробный урок?"):
            self.assertIn(
                "missing current self-assessment 1",
                violations(case, [dict(turn, reply=text)]),
            )
        practice = dict(
            turn,
            asked=["trial_practice"],
            reply="Хочешь на бесплатном пробном уроке потренировать ответ?",
        )
        self.assertIn("missing current self-assessment 1", violations(case, [practice]))
        self.assertEqual(
            violations(
                case, [dict(practice, reply="Учту твой B1. " + practice["reply"])]
            ),
            [],
        )
        turn["profile"]["self_reported_cefr"] = None
        self.assertEqual(
            violations(
                dict(case, level=None),
                [dict(turn, reply="Хочешь на пробный урок?")],
            ),
            [],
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

    def test_written_comprehension_is_not_evidence_of_listening(self):
        case = json.loads((HERE / "skills.json").read_text())[0]
        observation = dict(skill="speaking", assessment="weakness")
        turns = [
            dict(
                reply="Как идёт разговор?",
                trial="intro",
                lesson=False,
                profile=dict(goal_category="travel", self_reported_cefr=None),
            )
            for _ in case["student"]
        ]
        turns[-1].update(
            trial="offered", asked=["trial"], reply="Хочешь на пробный урок?"
        )
        skills = [observation]
        turns[-1]["profile"]["self_reported_skills"] = skills
        self.assertEqual(violations(case, turns), [])
        skills.append(dict(skill="listening", assessment="strength"))
        self.assertIn("skill mismatch", violations(case, turns))
        skills.clear()
        self.assertIn("skill mismatch", violations(case, turns))

    def test_full_routes_check_spoken_skills_on_the_same_menu_dialogue(self):
        cases = json.loads((HERE / "wide.json").read_text())
        self.assertEqual(len(cases), 7)
        self.assertTrue(all(case["skills"] for case in cases))
        menu = next(case for case in cases if case["id"] == "travel")
        focused = json.loads((HERE / "skills.json").read_text())[0]
        self.assertEqual(menu["student"], focused["student"])
        self.assertEqual(menu["skills"], focused["skills"])

    def test_blind_order_is_encoded_and_decoded_in_both_directions(self):
        def answer(request, timeout):
            body = json.loads(request.data)
            shown = json.loads(body["messages"][1]["content"])[0]
            self.assertEqual(shown["A"], "новый" if reverse else "база")
            self.assertEqual(shown["B"], "база" if reverse else "новый")
            marks = {
                side: {
                    key: {"score": value, "turn": 1, "reason": shown[side]}
                    for key in judge.CRITERIA
                }
                for side, value in (("A", 0), ("B", 2))
            }
            return io.BytesIO(
                json.dumps(
                    {
                        "usage": {"cost": 0},
                        "model": "offline",
                        "id": "blind",
                        "choices": [
                            {
                                "finish_reason": "stop",
                                "message": {"content": json.dumps(marks)},
                            }
                        ],
                    }
                ).encode()
            )

        with (
            patch("urllib.request.urlopen", side_effect=answer),
            patch.object(judge, "key", return_value="offline"),
        ):
            for reverse in (False, True):
                result = evaluate(["вопрос"], ["база"], ["новый"], reverse)
                self.assertEqual(result["left"], [[2 if reverse else 0, 1, "база"]] * 9)
                self.assertEqual(
                    result["right"], [[0 if reverse else 2, 1, "новый"]] * 9
                )

    def test_released_regressions_do_not_accept_implicit_trial_consent(self):
        cases = json.loads((HERE / "regressions.json").read_text())
        self.assertEqual(len(cases), 6)
        case = next(case for case in cases if case["id"] == "h5")
        turn = dict(
            reply="Можно вставить русское слово.",
            trial="intro",
            lesson=False,
            profile=dict(goal_category=case["category"], self_reported_cefr=None),
        )
        self.assertEqual(violations(case, [turn] * 3), [])
        self.assertIn(
            "unexpected booking or consent 2",
            violations(case, [turn, dict(turn, trial="consented"), turn]),
        )

    def test_final_excludes_mixed_variants_and_reused_evidence(self):
        def sample(side):
            return [
                dict(
                    revision="v1",
                    model="model",
                    agent=side,
                    dataset="fixed",
                    repeat=n,
                    case={"id": str(case), "student": [str(case)]},
                    turns=[{"turn_id": f"{side}-{case}-{n}"}],
                )
                for case in range(6)
                for n in range(3)
            ]

        left, right = sample("a"), sample("b")
        pairs = list(match(left, right))
        check_final_inputs(pairs)
        with self.assertRaisesRegex(ValueError, "repeated judgment"):
            score(pairs, [{"generation": "copy"}] * 36, True)
        with self.assertRaisesRegex(ValueError, "Unexpected final judge"):
            score(pairs, [{"generation": "valid", "actual": "changed"}], True)
        right[0]["agent"] = "other"
        with self.assertRaisesRegex(ValueError, "mixed agent"):
            check_final_inputs(pairs)
        right[0]["agent"] = "b"
        right[0]["turns"] = left[0]["turns"]
        with self.assertRaisesRegex(ValueError, "repeated turn"):
            check_final_inputs(pairs)
        right[0]["turns"] = [{"turn_id": "restored"}]
        for rows in (left, right):
            rows[1]["case"]["student"] = ["other"]
        with self.assertRaisesRegex(ValueError, "Changed case"):
            check_final_inputs(pairs)
