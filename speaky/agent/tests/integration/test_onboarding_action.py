import psycopg
import pytest

from . import onboarding
from .onboarding import (
    EXPERIENCE,
    GOAL,
    LEVEL,
    OFFER,
    Dialogue,
    ProfileAPI,
    application,
    facts,
    send,
)

pytestmark = pytest.mark.usefixtures("text_env", "db")


def test_only_delivered_topic_is_closed_on_return(
    db: psycopg.Connection,
) -> None:
    core, dialogue = ProfileAPI(), Dialogue()
    with application(core, dialogue) as api:
        assert send(api, "1", GOAL, acknowledge=False) == LEVEL
        assert send(api, "2", "/start") == LEVEL
        assert facts(dialogue)["questions"] == {}
    with application(core, dialogue) as api:
        assert send(api, "3", "/start") == EXPERIENCE
        assert facts(dialogue)["questions"] == {"level": "asked"}
    after_save, retry, resumed = [
        request["messages"][0]["content"] for request in dialogue.requests[-3:]
    ]
    assert all("### 15." in prompt for prompt in (after_save, retry, resumed))
    assert '"questions": {}' in after_save and '"questions": {}' in retry
    assert '"level": "asked"' in resumed
    assert dialogue.requests[-1]["messages"][-1]["content"] == "/start"
    assert db.execute(
        "SELECT asked_topics FROM agent.text_turns ORDER BY request_id"
    ).fetchall() == [(["level"],), (["level"],), (["experience"],)]
    assert db.execute(
        "SELECT body FROM agent.messages WHERE role='assistant' ORDER BY sequence_no"
    ).fetchall() == [(LEVEL,), (LEVEL,), (EXPERIENCE,)]


@pytest.mark.parametrize("legacy", [False, True])
def test_question_about_trial_is_not_consent_opportunity(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, legacy: bool
) -> None:
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = "A2"
    core.profile["self_reported_skills"] = [
        {"skill": "listening", "assessment": "strength", "description": "понимаю"},
        {
            "skill": "speaking",
            "assessment": "weakness",
            "description": "говорить трудно",
        },
    ]
    dialogue = Dialogue(reports={"Да": {"trial_intent": "accept", "trial_quote": "Да"}})
    dialogue.topics["Во время пробного можно говорить по-русски. Понятно?"] = "other"
    with application(core, dialogue) as api:
        if legacy:
            assert send(api, "1", GOAL) == OFFER
            db.execute(
                "UPDATE agent.messages SET body='Ты знаешь, как проходит пробный урок?' WHERE role='assistant'"
            )
        else:
            with monkeypatch.context() as patch:
                patch.setattr(
                    onboarding,
                    "OFFER",
                    "Во время пробного можно говорить по-русски. Понятно?",
                )
                assert send(api, "1", GOAL) != OFFER
            assert db.execute(
                "SELECT asked_topics FROM agent.text_turns"
            ).fetchone() == ([],)
    with application(core, dialogue) as api:
        assert send(api, "2", "Да") == OFFER
        assert facts(dialogue)["step"] == "offer_trial"
        send(api, "3", "Да")
        assert facts(dialogue)["step"] == "schedule_trial"


def test_unknown_level_and_counterquestion_do_not_consume_skills(
    db: psycopg.Connection,
) -> None:
    text = "В гостинице. Уровень не знаю. А ты ИИ?"
    dialogue = Dialogue(reports={text: {"experience": "В гостинице"}})
    core = ProfileAPI()
    dialogue.reports.setdefault(text, {}).update(
        {
            "act": "question",
            "unknown": ["level"],
            "skip_quote": "Уровень не знаю",
        }
    )
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        assert "?" not in send(api, "2", text)
        assert facts(dialogue)["step"] == "reply"
    with application(core, dialogue) as api:
        assert send(api, "3", "/start") == "Что уже получается?"
        assert facts(dialogue)["questions"] == {
            "experience": "answered",
            "level": "unknown",
        }
    assert db.execute(
        "SELECT asked_topics FROM agent.text_turns ORDER BY request_id"
    ).fetchall() == [(["level"],), ([],), (["strength"],)]


def test_quoting_a_counterquestion_does_not_make_it_an_unknown_answer() -> None:
    text = "А ты настоящий преподаватель или ИИ?"
    dialogue = Dialogue(reports={text: {"unknown": ["level"], "skip_quote": text}})
    core = ProfileAPI()
    dialogue.reports.setdefault(text, {}).update(
        {"act": "question", "unknown": None, "skip_quote": None}
    )
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", text)
    with application(core, dialogue) as api:
        assert send(api, "3", "/start") == EXPERIENCE
        assert facts(dialogue)["questions"] == {"level": "asked"}


def test_known_difficulty_allows_offer_without_inventing_a_strength(
    db: psycopg.Connection,
) -> None:
    text = "Для работы, у меня A2, быстрые цифры на слух не понимаю."
    report = {
        "category": "work",
        "goal_quote": "Для работы",
        "level": "A2",
        "skills": [
            {
                "skill": "listening",
                "assessment": "weakness",
                "description": "быстрые цифры на слух не понимаю",
            }
        ],
    }
    core, dialogue = ProfileAPI(), Dialogue(reports={text: report})
    with application(core, dialogue) as api:
        assert send(api, "1", text) == OFFER
        assert facts(dialogue)["step"] == "offer_trial"
    with application(core, dialogue) as api:
        assert "?" not in send(api, "2", "/start")
        assert "strength" not in facts(dialogue)["questions"]
        assert facts(dialogue)["questions"]["weakness"] == "answered"
    assert db.execute(
        "SELECT asked_topics FROM agent.text_turns ORDER BY request_id"
    ).fetchall() == [(["trial"],), ([],)]


def test_refusal_to_estimate_level_before_a_counterquestion_survives_restart() -> None:
    text = "Учила по песням. На какой это уровень тянет, даже гадать не буду. А если забуду слово?"
    core = ProfileAPI()
    dialogue = Dialogue(reports={text: {"experience": "Учила по песням"}})
    dialogue.reports.setdefault(text, {}).update(
        {
            "act": "question",
            "declined": ["level"],
            "skip_quote": "даже гадать не буду",
        }
    )
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        assert "?" not in send(api, "2", text)
        assert facts(dialogue)["step"] == "reply"
    with application(core, dialogue) as api:
        assert send(api, "3", "/start") == "Что уже получается?"
        assert facts(dialogue)["questions"] == {
            "experience": "answered",
            "level": "declined",
        }


@pytest.mark.parametrize(
    ("level", "question", "topic"),
    [("A2", "Что пока сложно?", "weakness"), (None, "Что уже получается?", "strength")],
)
def test_reported_difficulty_is_enough_after_either_skill_question(
    db: psycopg.Connection, level: str | None, question: str, topic: str
) -> None:
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = level
    text = "Когда называют номер заказа, я путаю цифры."
    dialogue = Dialogue(
        reports={
            "Уровень не знаю": {"unknown": ["level"], "skip_quote": "Уровень не знаю"},
            text: {
                "skills": [
                    {
                        "skill": "listening",
                        "assessment": "weakness",
                        "description": "путаю цифры",
                    }
                ]
            },
        }
    )
    with application(core, dialogue) as api:
        if level is None:
            assert send(api, "1", GOAL) == LEVEL
            assert send(api, "1b", "Уровень не знаю") == EXPERIENCE
        assert send(api, "2", GOAL if level else "/start") == question
        assert send(api, "3", text) == OFFER
        assert facts(dialogue)["step"] == "offer_trial"
        assert facts(dialogue)["questions"].get("strength") == (
            None if level else "asked"
        )
    with application(core, dialogue) as api:
        assert "?" not in send(api, "4", "/start")
        assert facts(dialogue)["step"] == "offered"
    earlier = [] if level else [(["level"],), (["experience"],)]
    assert db.execute(
        "SELECT asked_topics FROM agent.text_turns ORDER BY request_id"
    ).fetchall() == [*earlier, ([topic],), (["trial"],), ([],)]


@pytest.mark.parametrize("reply", ["Да.", "Понятно."])
def test_resume_interrupted_difficulty_after_an_explanation(
    db: psycopg.Connection, reply: str
) -> None:
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = "A2"
    difficulty = "Трудно самой начать встречу."
    dialogue = Dialogue(
        reports={
            difficulty: {
                "skills": [
                    {
                        "skill": "speaking",
                        "assessment": "weakness",
                        "description": difficulty,
                    }
                ]
            }
        }
    )
    dialogue.reports.setdefault("А я с человеком разговариваю или с ИИ?", {}).update(
        {"act": "question"}
    )
    dialogue.reports.setdefault(reply, {}).update({"act": "acknowledgement"})
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        assert facts(dialogue)["step"] == "weakness"
        send(api, "2", "А я с человеком разговариваю или с ИИ?")
        assert facts(dialogue)["step"] == "reply"
    with application(core, dialogue) as api:
        send(api, "3", reply)
        assert not dialogue.requests[-1].get("tools")
        assert "record_profile" not in dialogue.requests[-1]["messages"][0]["content"]
        assert not core.patches
        assert facts(dialogue)["trial"] == "intro"
        assert facts(dialogue)["step"] == "weakness"
        assert facts(dialogue)["questions"]["weakness"] == "asked"
        assert "strength" not in facts(dialogue)["questions"]
        assert send(api, "4", difficulty) == OFFER
        assert core.patches[-1]["changes"]["self_reported_skills"] == [
            {"skill": "speaking", "assessment": "weakness", "description": difficulty}
        ]
        assert facts(dialogue)["questions"]["weakness"] == "answered"
    assert db.execute(
        "SELECT asked_topics FROM agent.text_turns ORDER BY request_id"
    ).fetchall() == [(["weakness"],), ([],), (["weakness"],), (["trial"],)]


@pytest.mark.parametrize("reply", ["Понятно.", "/start"])
def test_do_not_retry_an_unanswered_difficulty_without_an_interruption(
    reply: str,
) -> None:
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = "A2"
    dialogue = Dialogue()
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", reply)
        assert facts(dialogue)["step"] == "strength"


@pytest.mark.parametrize("prior_offer", [False, True])
def test_yes_to_help_after_a_loss_is_not_trial_consent(
    db: psycopg.Connection, prior_offer: bool
) -> None:
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = "B1"
    if prior_offer:
        core.profile["self_reported_skills"] = [
            {
                "skill": "speaking",
                "assessment": "weakness",
                "description": "трудно говорить",
            }
        ]
    message = "У подруги умер папа. Пытаюсь написать ей, но всё стираю."
    request = "Запиши меня на пробный урок."
    dialogue = Dialogue(
        reports={
            message: {
                "skills": [
                    {
                        "skill": "writing",
                        "assessment": "weakness",
                        "description": "Пытаюсь написать ей, но всё стираю",
                    }
                ]
            },
            request: {"trial_intent": "request", "trial_quote": request},
        }
    )
    dialogue.reports[message] = {"act": "support"}
    dialogue.reports.setdefault("Да", {}).update({"act": "wording"})
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        assert send(api, "2", message) == onboarding.HELP
        assert facts(dialogue)["step"] == "support"
    with application(core, dialogue) as api:
        assert send(api, "3", "Да") == onboarding.WORDING
        assert facts(dialogue)["step"] == "wording"
        assert facts(dialogue)["trial"] == ("offered" if prior_offer else "intro")
        assert db.execute(
            "SELECT asked_topics,trial_decision FROM agent.text_turns WHERE request_id IN ('2','3') ORDER BY request_id"
        ).fetchall() == [([], None), ([], None)]
        send(api, "4", request)
        assert facts(dialogue)["step"] == "schedule_trial"


def test_an_unsolicited_sales_pitch_after_loss_is_not_delivered(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = ProfileAPI()
    message = "У неё вчера не стало мамы."
    dialogue = Dialogue()
    dialogue.reports.setdefault(message, {}).update({"act": "support"})
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        monkeypatch.setattr(onboarding, "HELP", OFFER)
        reply = send(api, "2", message)
        assert "пробн" not in reply
        assert db.execute(
            "SELECT asked_topics FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ([],)
