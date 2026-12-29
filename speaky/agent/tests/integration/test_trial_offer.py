import psycopg
import pytest

from . import test_onboarding
from .test_onboarding import Dialogue, application, send
from .test_profile import ProfileAPI, facts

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
        assert facts(dialogue)["step"] == ["strength", "weakness"]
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
