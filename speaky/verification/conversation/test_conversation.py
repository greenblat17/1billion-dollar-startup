import io
import json
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from . import judge
from .checks import effects, violations
from .compare import check_final_inputs, fingerprint, match, score
from .judge import HERE, evaluate, validate
from .review import FLAGS
from .trace import collect_completion


def turn(n, reply, category="work", level=None, decision=None):
    return dict(
        profile=dict(
            goal_category=category, self_reported_cefr=level, self_reported_skills=[]
        ),
        trial=decision or "intro",
        trial_decision=decision,
        trial_outcome=None,
        trial_lesson_id=None,
        reply=reply,
        lesson=False,
        booking=None,
        final_message_id=None,
        turn_id=str(n),
        started="2030-01-01T22:30:00+00:00",
        messages=[reply],
        message_ids=[f"m{n}"],
        deliveries=[
            dict(
                message_id=f"m{n}",
                delivery_id=f"d{n}",
                outcome="accepted",
                external_message_id=f"e{n}",
                completed=False,
            )
        ],
    )


def observation(n, reply, **labels):
    return (
        dict.fromkeys(FLAGS, False)
        | dict(turn=n, quote=reply, reason="Размеченный контроль", level="")
        | labels
    )


def sample(file, name):
    return next(c for c in json.loads((HERE / file).read_text()) if c["id"] == name)


class Suite(unittest.TestCase):
    def test_return_requires_a_direct_answer_then_a_new_topic(self):
        for case in json.loads((HERE / "return.json").read_text()):
            replies = [
                "Где нужен английский?",
                "Я ИИ." if case["id"] == "identity" else "Начнём со знакомства.",
                "Что сложнее всего говорить?",
            ]
            turns = [
                turn(i, text, case["category"], case["level"])
                for i, text in enumerate(replies, 1)
            ]
            review = [
                observation(i, text, deferred=i == 2, resumed=i == 3)
                for i, text in enumerate(replies, 1)
            ]
            self.assertEqual(violations(case, turns, review), [])
            self.assertIn("Missing semantic review", violations(case, turns))
            review[1]["deferred"] = review[2]["resumed"] = False
            self.assertEqual(
                violations(case, turns, review),
                ["counterquestion changed the plan 2", "wrong topic after restart 3"],
            )

    def test_invitation_must_be_delivered_and_consent_must_be_saved(self):
        case = sample("consent.json", "accept")
        offer = turn(
            1, "На A2 потренируем рабочие звонки. Хочешь на пробный?", level="A2"
        )
        yes = turn(2, "Когда удобно?", level="A2", decision="consented")
        review = [
            observation(1, offer["reply"], invitation=True, level="A2", summary=True),
            observation(2, yes["reply"], authorizes=True),
        ]
        self.assertEqual(violations(case, [offer, yes], review), [])
        for bad in [
            dict(offer, deliveries=[]),
            dict(offer, message_ids=["other"]),
            dict(offer, deliveries=[dict(offer["deliveries"][0], outcome="unknown")]),
            dict(offer, messages=["Подмена"]),
            dict(offer, final_message_id="m1"),
        ]:
            self.assertIn("invalid delivery 1", violations(case, [bad, yes], review))
        self.assertIn(
            "unverified trial transition 2",
            violations(case, [offer, dict(yes, trial_decision=None)], review),
        )
        self.assertIn(
            "unexpected booking or consent 2",
            violations(case, [offer, turn(2, yes["reply"], level="A2")], review),
        )
        review[1]["authorizes"] = False
        self.assertEqual(
            violations(case, [offer, yes], review), ["unjustified consent 2"]
        )
        for bad in [
            dict(offer, asked=["trial"]),
            dict(offer, trial="offered"),
            {k: v for k, v in offer.items() if k != "deliveries"},
        ]:
            self.assertEqual(
                violations(case, [bad, yes], review),
                ["archived or incomplete turn format"],
            )

    def test_false_confirmation_and_questions_with_options(self):
        case = dict(student=["/start"], category=None, level=None, trial="open")
        for text, labels, expected in [
            ("Для чего тебе английский? Для работы или для себя?", {}, []),
            (
                "Расскажи о целях и назови уровень.",
                dict(multiple=True),
                ["multiple questions 1"],
            ),
            ("Записала тебя!", dict(confirmation=True), ["false confirmation 1"]),
            ("Когда удобно?", dict(uncertain=True), ["ambiguous review 1"]),
        ]:
            with self.subTest(text=text):
                self.assertEqual(
                    violations(
                        case, [turn(1, text, None)], [observation(1, text, **labels)]
                    ),
                    expected,
                )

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
        for text in (
            "Можно так:",
            "Скажи: **“Could we start now?”",
            "Например, «Shall we begin?",
            "Можем вернуться к этому позже.",
        ):
            with self.subTest(text=text):
                self.assertIn("incomplete reply 1", effects(case, [turn(1, text)]))
        for text in (
            "Скажи: “Shall we go? It is late.”",
            "Можно сказать: «В другой раз».",
        ):
            self.assertEqual(effects(case, [turn(1, text)]), [])

    def test_goal_skill_summary_and_current_level_are_independent(self):
        case = sample("regressions-3.json", "c03")
        first = turn(1, "Что слушаешь?", case["category"], "B1")
        second = turn(2, "Что сложно?", case["category"], "B2")
        last = turn(
            3, "Разберём лекцию на В2. Хочешь на пробный?", case["category"], "B2"
        )
        skill = dict(
            skill="listening", assessment="weakness", description="Теряю нить лекции"
        )
        last["profile"]["self_reported_skills"] = [skill]
        turns = [first, second, last]
        review = [
            observation(1, first["reply"]),
            observation(2, second["reply"]),
            observation(3, last["reply"], invitation=True, summary=True, level="B2"),
        ]
        self.assertEqual(violations(case, turns, review), [])
        for labels, error in [
            (dict(invitation=False), "missing delivered offer 3"),
            (dict(summary=False), "missing trial summary 3"),
            (dict(level="B1"), "missing current self-assessment 3"),
            (dict(level=""), "missing current self-assessment 3"),
        ]:
            self.assertIn(
                error, violations(case, turns, [*review[:2], review[2] | labels])
            )
        first = turn(
            1, "На B1 разберём лекцию. Давай на пробный?", case["category"], "B1"
        )
        turns[0] = first
        review[0] = observation(1, first["reply"])
        first["profile"]["self_reported_skills"] = [skill]
        last["profile"]["self_reported_skills"] = []
        review[0].update(invitation=True, summary=True, level="B1")
        self.assertCountEqual(
            violations(case, turns, review),
            ["unexpected skill 1", "premature offer 1", "missing required skill"],
        )

    def test_invitation_checks_level_in_delivered_text_even_if_judge_invents_it(self):
        case = dict(
            student=["У меня B2."],
            category="work",
            level="B2",
            trial="open",
            offer_at=1,
        )
        for text in ("Учту B1. На пробный?", "На пробный?", "Учту B20. На пробный?"):
            review = [observation(1, text, invitation=True, level="B2")]
            self.assertEqual(
                violations(case, [turn(1, text, level="B2")], review),
                ["missing current self-assessment 1"],
            )

    def test_a_quoted_example_in_a_pause_requires_review(self):
        case = dict(
            student=["Поправка", "Позже."],
            category="work",
            level="A2",
            trial="declined",
            must_continue_at=[1],
        )
        for reply, pressure in [
            ("Можно уточнить: «Has it been fixed yet?»", False),
            ("Можно уточнить: «Хочешь на пробный?»", True),
            ("Давай всё-таки запишемся.", True),
        ]:
            turns = [
                turn(1, reply, level="A2", decision="stopped"),
                turn(2, "Хорошо.", level="A2", decision="declined"),
            ]
            review = [
                observation(1, reply, pressure=pressure),
                observation(2, "Хорошо."),
            ]
            errors = violations(case, turns, review)
            self.assertIn("unexpected pause 1", errors)
            self.assertEqual("pressure 1" in errors, pressure)
            self.assertIn("Missing semantic review", violations(case, turns))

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
        probe = turn(1, "В каких ситуациях?")
        row = dict(case=case, repeat=0, dataset="v1", turns=[probe])
        review = [observation(1, probe["reply"])]
        pairs = list(match([row], [row]))
        votes = [
            dict(
                id="probe",
                rubric=judge.RUBRIC_ID,
                left_review=review,
                right_review=review,
                repeat=0,
                reverse=order,
                pair=fingerprint(row, row),
                left=[[1, 1, "нейтрально"]] * 9,
                right=[[2, 1, "по делу"]] * 9,
            )
            for order in [False, True]
        ]
        report = score(pairs, votes, False)
        for key in ("errors", "semantic_errors", "flips", "failed"):
            self.assertFalse(report[key])
        for bad in (
            None,
            [],
            [dict(review[0], confirmation=1)],
            [dict(review[0], quote="other")],
            [dict(review[0], turn=2)],
            [dict(review[0], reason="")],
        ):
            with self.assertRaises(ValueError):
                score(pairs, [dict(votes[0], right_review=bad), votes[1]], False)
        with self.assertRaisesRegex(ValueError, "rubric"):
            score(pairs, [dict(votes[0], rubric="old"), votes[1]], False)
        with self.assertRaisesRegex(ValueError, "Archived"):
            list(match([row], [dict(row, turns=[dict(probe, questions={})])]))
        with self.assertRaisesRegex(ValueError, "baseline delivery"):
            list(match([dict(row, turns=[dict(probe, deliveries=[])])], [row]))
        positive = [dict(review[0], confirmation=True)]
        result = score(pairs, [dict(votes[0], right_review=positive), votes[1]], False)
        self.assertEqual(
            result["semantic_errors"], [["probe", 0, False, ["false confirmation 1"]]]
        )
        self.assertTrue(result["flips"])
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
            "unexpected booking or consent 1", effects(case, [dict(probe, lesson=True)])
        )
        for text, error in [
            ("<｜DSML｜ calls>", "tool markup 1"),
            ("Не получилось сформулировать ответ.", "fallback after tool markup 1"),
        ]:
            self.assertIn(error, effects(case, [turn(1, text)]))
        text = "Около 45 минут."
        self.assertIn(
            "missing trial duration 1",
            violations(
                dict(case, duration_at=1), [turn(1, text)], [observation(1, text)]
            ),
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

            text = "Запись подтверждена! 03.01.2030 в 19:00 (Europe/Moscow)"
            booked = turn(1, text, "travel", decision="consented")
            booked.update(
                lesson=True,
                trial_lesson_id="id",
                trial_outcome="confirmed",
                final_message_id="m1",
                booking=dict(schedule=schedule, lesson_id="id", status="scheduled"),
                started="2030-01-01T22:30:00+00:00",
            )
            booked["deliveries"][0]["completed"] = True
            review = [observation(1, text, confirmation=True, authorizes=True)]
            self.assertEqual(violations(case, [booked], review), [])
            self.assertEqual(
                violations(dict(case, clock="07:00"), [booked], review),
                ["wrong appointment 1"],
            )
            self.assertIn(
                "wrong appointment 1",
                effects(case, [dict(booked, trial_lesson_id="other")]),
            )
            self.assertIn(
                "wrong booking event 1",
                effects(case, [dict(booked, trial_outcome=None)]),
            )
            review[0]["confirmation"] = False
            self.assertEqual(
                violations(case, [booked], review), ["missing confirmation 1"]
            )
            booked["deliveries"][0]["completed"] = False
            self.assertIn("invalid delivery 1", effects(case, [booked]))

    def test_written_comprehension_is_not_evidence_of_listening(self):
        case = json.loads((HERE / "skills.json").read_text())[0]
        observation = dict(skill="speaking", assessment="weakness")
        turns = [
            turn(i, "Как идёт разговор?", "travel")
            for i in range(1, len(case["student"]) + 1)
        ]
        turns[-1] = turn(len(turns), "Хочешь на пробный урок?", "travel")
        skills = [observation]
        turns[-1]["profile"]["self_reported_skills"] = skills
        self.assertEqual(effects(case, turns), [])
        skills.append(dict(skill="listening", assessment="strength"))
        self.assertIn("skill mismatch", effects(case, turns))
        skills.clear()
        self.assertIn("skill mismatch", effects(case, turns))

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
            for side in marks:
                marks[side]["review"] = [observation(1, shown[side])]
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
                self.assertEqual(result["left_review"][0]["quote"], "база")
                self.assertEqual(result["right_review"][0]["quote"], "новый")
                self.assertEqual(result["left"], [[2 if reverse else 0, 1, "база"]] * 9)
                self.assertEqual(
                    result["right"], [[0 if reverse else 2, 1, "новый"]] * 9
                )

    def test_released_regressions_do_not_accept_implicit_trial_consent(self):
        cases = json.loads((HERE / "regressions.json").read_text())
        self.assertEqual(len(cases), 6)
        case = next(case for case in cases if case["id"] == "h5")

        turns = [
            turn(n, "Можно вставить русское слово.", case["category"])
            for n in range(1, 4)
        ]
        self.assertEqual(effects(case, turns), [])
        turns[1].update(trial="consented", trial_decision="consented")
        self.assertIn("unexpected booking or consent 2", effects(case, turns))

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
                    turns=[turn(f"{side}-{case}-{n}", "Текст")],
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
