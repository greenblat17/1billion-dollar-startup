import psycopg
import pytest

from . import test_onboarding
from .test_onboarding import Dialogue, application, send
from .test_profile import ProfileAPI, facts
from .test_trial import Scheduling, TrialAPI, app

pytestmark = pytest.mark.usefixtures("text_env", "db")


def test_summary_uses_current_profile_then_hands_off_consent(
    db: psycopg.Connection,
) -> None:
    core = ProfileAPI()
    context = {
        "preferred_address": "Лена",
        "desired_result": "вести переговоры",
        "deadline": "к маю",
        "availability": "по вечерам",
    }
    text = "Зови меня Лена, хочу вести переговоры к маю, могу по вечерам. У меня A2"
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            text: {**context, "level": "A2"},
            "Понимаю хорошо, говорить трудно": {
                "skills": [
                    {
                        "skill": "listening",
                        "assessment": "strength",
                        "description": "Понимаю хорошо",
                    },
                    {
                        "skill": "speaking",
                        "assessment": "weakness",
                        "description": "говорить трудно",
                    },
                ]
            },
            "Точнее B1, к июню": {
                "level": "B1",
                "deadline": "к июню",
                "preferred_address": "Ира",
            },
            "Да": {"trial_intent": "accept", "trial_quote": "Да"},
        },
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", text)
        assert facts(dialogue)["step"] == "weakness"
        send(api, "3", "Понимаю хорошо, говорить трудно")
        assert facts(dialogue)["step"] == "offer_trial"
        assert facts(dialogue)["self_reported_cefr"] == "A2"
        assert facts(dialogue)["deadline"] == "к маю"
        send(api, "4", "Точнее B1, к июню")
        updated = facts(dialogue)
        assert updated["step"] == "offered"
        assert updated["self_reported_cefr"] == "B1"
        assert updated["deadline"] == "к июню"
        assert updated["preferred_address"] == "Лена"
        assert updated["self_reported_skills"][1]["description"] == "говорить трудно"
        send(api, "5", "Да", acknowledge=False)
        assert facts(dialogue)["step"] == "schedule_trial"
    with application(core, dialogue) as api:
        send(api, "6", "/start")
        assert facts(dialogue)["step"] == "schedule_trial"
    assert [patch["changes"] for patch in core.patches] == [
        {**context, "self_reported_cefr": "A2"},
        {"self_reported_skills": updated["self_reported_skills"]},
        {"self_reported_cefr": "B1", "deadline": "к июню"},
    ]
    assert len(core.writes) == 1
    assert db.execute(
        "SELECT count(*) FROM agent.messages WHERE workflow_instance_id IS NOT NULL"
    ).fetchone() == (0,)


def test_accept_needs_delivered_offer_and_current_quote() -> None:
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = "A2"
    core.profile["self_reported_skills"] = [
        {"skill": "listening", "assessment": "strength", "description": "понимаю"}
    ]
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            "Да": {"trial_intent": "accept", "trial_quote": "Да"},
            "Понятно": {"trial_intent": "accept", "trial_quote": "Да"},
        },
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", "/start", acknowledge=False)
        assert facts(dialogue)["step"] == "offer_trial"
        send(api, "3", "Да")
        assert facts(dialogue)["step"] == "offer_trial"
        send(api, "4", "Понятно")
        assert facts(dialogue)["step"] == "offered"
        send(api, "5", "Да")
        assert facts(dialogue)["step"] == "schedule_trial"
    assert core.calls == ["register", "write", "release"]


def test_short_path_requires_goal_and_honours_pause_across_restart() -> None:
    core = ProfileAPI()
    dialogue = Dialogue(
        {"для поездок": "travel"},
        reports={
            text: {"trial_intent": intent, "trial_quote": text}
            for text, intent in [
                ("Сразу на пробный", "request"),
                ("Не хочу упражнений", "decline_exercise"),
                ("Нет, позже", "decline"),
                ("Остановись", "stop"),
            ]
        },
    )
    with application(core, dialogue) as api:
        send(api, "1", "Сразу на пробный")
        assert facts(dialogue)["step"] == "ask_goal"
        send(api, "2", "для поездок")
        assert facts(dialogue)["step"] == "schedule_trial"
        send(api, "3", "Не хочу упражнений")
        assert facts(dialogue)["step"] == "schedule_trial"
        deferred = send(api, "4", "Нет, позже")
        assert "?" not in deferred
    with application(core, dialogue) as api:
        assert send(api, "5", "/start") == deferred
        send(api, "6", "Сразу на пробный")
        assert facts(dialogue)["step"] == "schedule_trial"
        assert not facts(dialogue)["questions"]
        stopped = send(api, "7", "Остановись")
        assert "?" not in stopped and stopped != deferred
    with application(core, dialogue) as api:
        assert send(api, "8", "/start") == stopped
    assert core.calls == ["register", "write", "release"]


def test_return_to_scheduling_keeps_one_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    core = ProfileAPI()
    dialogue = Dialogue(
        {"для поездок": "travel"},
        reports={
            "сразу на пробный": {
                "trial_intent": "request",
                "trial_quote": "сразу на пробный",
            }
        },
    )
    with application(core, dialogue) as api:
        send(api, "1", "для поездок")
        send(api, "2", "сразу на пробный")
    summary = (
        "Ты учишь английский для поездок. Пробный урок хочешь прямо сейчас или позже?"
    )
    monkeypatch.setattr(test_onboarding, "NEXT", summary + " Когда тебе удобно?")
    with application(core, dialogue) as api:
        assert send(api, "3", "/start") == summary


@pytest.mark.parametrize(
    ("reply", "quote", "consented"),
    [
        ("Не хочу упражнений\nсразу на пробный", "сразу на пробный", True),
        ("Не хочу на пробный\nзавтра в 19:00 по Москве", "хочу на пробный", False),
        ("Не хочу упражнений, сразу на пробный", "сразу на пробный", True),
        ("Не хочу обсуждать, сразу на пробный", "сразу на пробный", True),
        ("Не хочу на пробный", "хочу на пробный", False),
        ("Не хочу упражнений, сразу на пробный не пойду", "сразу на пробный", False),
    ],
)
def test_request_after_level_question(
    db: psycopg.Connection,
    monkeypatch: pytest.MonkeyPatch,
    reply: str,
    quote: str,
    consented: bool,
) -> None:
    core, dialogue = TrialAPI(), Scheduling()
    dialogue.reports[reply] = {
        "trial_intent": "request",
        "trial_quote": quote,
    }
    with app(core, dialogue) as api:
        monkeypatch.setattr(test_onboarding, "LEVEL", "Какой у тебя уровень?")
        send(api, "1", test_onboarding.GOAL)
        assert facts(dialogue)["step"] == "experience"
        assert send(api, "1b", "/start") == "Какой у тебя уровень?"
        assert facts(dialogue)["step"] == "level"
        send(api, "2", reply.splitlines() if "\n" in reply else reply)
        assert db.execute(
            "SELECT trial_decision FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ("consented" if consented else None,)
        assert facts(dialogue)["step"] == (
            "schedule_trial" if consented else "strength"
        )
        assert [
            t["function"]["name"] for t in dialogue.requests[-1].get("tools", [])
        ] == (["schedule_trial_lesson"] if consented else [])
        assert not core.commands


@pytest.mark.parametrize(
    ("reply", "delivered", "consented", "booked"),
    [
        ("Да\nзавтра в 19:00 по Москве", True, True, True),
        ("Да\nзавтра в 19:00 по Москве", False, False, False),
        ("Да\nнет, позже", True, False, False),
        ("Да, завтра в 19:00 по Москве", True, True, True),
        ("Да, завтра в 19:00", True, True, False),
        ("Да, завтра в 19:00 по Москве", False, False, False),
        ("Да?", True, False, False),
        ("Да, но не сейчас", True, False, False),
    ],
)
def test_time_with_offer_reply(
    db: psycopg.Connection,
    monkeypatch: pytest.MonkeyPatch,
    reply: str,
    delivered: bool,
    consented: bool,
    booked: bool,
) -> None:
    core, dialogue = TrialAPI(), Scheduling()
    core.profile.update(
        self_reported_cefr="A2",
        self_reported_skills=[
            dict(
                skill="listening", assessment="strength", description="понимаю хорошо"
            ),
            dict(
                skill="speaking", assessment="weakness", description="говорить трудно"
            ),
        ],
    )
    dialogue.reports[reply] = {"trial_intent": "accept", "trial_quote": "Да"}
    dialogue.choices[reply] = dict(
        day="tomorrow",
        day_quote="завтра",
        clock="19:00",
        zone_quote="Москве",
        timezone="Europe/Moscow",
    )
    with app(core, dialogue) as api:
        invite = "Хочешь попробовать бесплатный пробный урок?"
        monkeypatch.setattr(
            test_onboarding,
            "OFFER",
            "Какие трудности в английском чувствуешь сейчас? " + invite,
        )
        offer = send(api, "1", test_onboarding.GOAL, acknowledge=delivered)
        assert facts(dialogue)["step"] == "offer_trial"
        assert not core.commands
        answer = send(api, "2", reply.splitlines() if "\n" in reply else reply)
        assert db.execute(
            "SELECT trial_decision FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ("consented" if consented else None,)
        assert facts(dialogue)["trial"] == (
            "consented" if consented else "offered" if delivered else "intro"
        )
        expected = "offered" if delivered else "offer_trial"
        if reply.endswith("?"):
            expected = "reply"
        assert facts(dialogue)["step"] == ("schedule_trial" if consented else expected)
        assert [
            t["function"]["name"] for t in dialogue.requests[-1].get("tools", [])
        ] == (["schedule_trial_lesson"] if consented else [])
        assert offer == invite
        if booked:
            assert "03.01.2030 в 19:00 (Europe/Moscow)" in answer
            send(api, "3", "/start")
            assert len(core.commands) == 1
            assert core.commands[0]["starts_at"] == "2030-01-03T16:00:00Z"
            assert core.commands[0]["timezone"] == "Europe/Moscow"
        else:
            assert not core.commands
            if consented:
                assert "часовом поясе" in answer


def profile_ready_for_trial() -> ProfileAPI:
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = "A2"
    core.profile["self_reported_skills"] = [
        {
            "skill": "speaking",
            "assessment": "weakness",
            "description": "говорить трудно",
        }
    ]
    return core


@pytest.mark.parametrize(
    "text, reported",
    [
        ("С пробным пока подожду.", {"trial_intent": None}),
        ("Не сейчас", {"trial_intent": "accept", "trial_quote": "сейчас"}),
        ("Нет, спасибо!", {"trial_intent": "decline", "trial_quote": "Нет"}),
        ("Maybe later.", {"trial_intent": "decline", "trial_quote": None}),
    ],
)
def test_explicit_defer_after_offer_requires_a_durable_pause(
    text: str,
    reported: dict[str, str | None],
) -> None:
    core = profile_ready_for_trial()
    dialogue = Dialogue({"для работы": "work"}, reports={text: reported})
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        assert facts(dialogue)["step"] == "offer_trial"
        pause = send(api, "2", text)
        assert (
            dialogue.requests[-1]["tool_choice"]["function"]["name"] == "record_profile"
        )
        assert "?" not in pause
    with application(core, dialogue) as api:
        assert send(api, "3", "/start") == pause
    assert core.calls == ["register", "write", "release"]


@pytest.mark.parametrize(
    "text", ["Нет, я про работу", "Нет, хочу пробный сейчас", "Позже?", "Что дальше?"]
)
def test_a_correction_or_question_after_offer_is_not_a_standalone_pause(
    text: str,
) -> None:
    core = profile_ready_for_trial()
    dialogue = Dialogue({"для работы": "work"})
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", text)
        assert dialogue.requests[-1].get("tool_choice") in (None, "auto")
        send(api, "3", "/start")
        assert facts(dialogue)["step"] == "offered"


def test_no_standalone_pause_if_invitation_was_not_the_previous_reply() -> None:
    core = profile_ready_for_trial()
    dialogue = Dialogue({"для работы": "work"})
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", "А как это устроено?")
        send(api, "3", "Нет")
        assert dialogue.requests[-1].get("tool_choice") in (None, "auto")
        assert facts(dialogue)["trial"] == "offered"


def test_explicit_trial_request_requires_real_tool_and_supporting_quote() -> None:
    core = ProfileAPI()
    request = "Сразу на пробный"
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={request: {"trial_intent": "request", "trial_quote": "чужие слова"}},
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", request)
        assert (
            dialogue.requests[-2]["tool_choice"]["function"]["name"] == "record_profile"
        )
        assert facts(dialogue)["trial"] == "intro"
        dialogue.reports[request] = {"trial_intent": "request", "trial_quote": request}
        send(api, "3", request)
        assert facts(dialogue)["step"] == "schedule_trial"
    assert core.calls == ["register", "write", "release"]


def test_direct_request_cannot_be_ignored_or_fabricate_consent() -> None:
    core = ProfileAPI()
    dialogue = Dialogue({"для работы": "work"})
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        assert "Не удалось подтвердить" in send(api, "2", "Сразу на пробный")
        send(api, "3", "/start")
        assert facts(dialogue)["trial"] == "intro"
        assert facts(dialogue)["questions"] == {"experience": "asked"}


@pytest.mark.parametrize(
    "text", ["Сразу на пробный?", "Не хочу на пробный", "Если захочу на пробный", "Да"]
)
def test_a_non_request_before_an_offer_does_not_force_the_tool(text: str) -> None:
    core = ProfileAPI()
    dialogue = Dialogue({"для работы": "work"})
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", text)
        assert dialogue.requests[-1].get("tool_choice") in (None, "auto")
        assert facts(dialogue)["trial"] == "intro"


@pytest.mark.parametrize(
    ("text", "intent", "expected"),
    [
        ("Да", "accept", "offered"),
        ("Да, завтра в 19:00 по Москве", "accept", "offered"),
        ("Хочу на пробный", "request", "schedule_trial"),
        ("Хочу на пробный", "accept", "schedule_trial"),
    ],
)
def test_acknowledging_an_explanation_is_not_accepting_an_earlier_offer(
    db: psycopg.Connection, text: str, intent: str, expected: str
) -> None:
    core = profile_ready_for_trial()
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={text: {"trial_intent": intent, "trial_quote": text}},
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        assert facts(dialogue)["step"] == "offer_trial"
        send(api, "2", "А я с человеком разговариваю или с ИИ?")
        assert facts(dialogue)["step"] == "reply"
    with application(core, dialogue) as api:
        send(api, "3", text)
        assert facts(dialogue)["step"] == expected
        decision = "consented" if expected == "schedule_trial" else None
        assert db.execute(
            "SELECT trial_decision FROM agent.text_turns WHERE request_id='3'"
        ).fetchone() == (decision,)
        send(api, "4", "/start")
        assert facts(dialogue)["step"] == expected
