import psycopg
import pytest

from . import onboarding
from .helpers import ACK, URL, accepted
from .onboarding import Dialogue, ProfileAPI, application, facts, send
from .scheduling import Scheduling, TrialAPI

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
    dialogue.inspections[onboarding.REPLY] = "continuation"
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
    dialogue.inspections[onboarding.REPLY] = "continuation"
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


def test_return_to_scheduling_keeps_one_question() -> None:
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
    with application(core, dialogue) as api:
        question = send(api, "3", "/start")
        assert (
            "Когда" in question
            and "часовом поясе" in question
            and question.count("?") == 1
        )
        assert facts(dialogue)["trial"] == "consented"
        assert not dialogue.requests[-1].get("tools")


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
    if not consented:
        dialogue.readings[reply] = {"trial_intent": None}
    with application(core, dialogue) as api:
        dialogue.inspections["Какой у тебя уровень?"] = "level"
        monkeypatch.setattr(onboarding, "LEVEL", "Какой у тебя уровень?")
        assert send(api, "1", onboarding.GOAL) == "Какой у тебя уровень?"
        assert facts(dialogue)["step"] == "level"
        send(api, "2", reply.splitlines() if "\n" in reply else reply)
        assert db.execute(
            "SELECT trial_decision FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ("consented" if consented else None,)
        assert facts(dialogue)["step"] == (
            "schedule_trial" if consented else "experience"
        )
        assert not dialogue.requests[-1].get("tools")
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
        clock_quote="19:00",
        period="24h",
        zone_quote="Москве",
        timezone="Europe/Moscow",
    )
    if reply in ("Да?", "Да, но не сейчас", "Да\nнет, позже"):
        dialogue.readings[reply] = {
            "act": "question" if reply == "Да?" else "ordinary",
            "trial_intent": None,
            "time": "invalid",
        }
    with application(core, dialogue) as api:
        invite = "Хочешь попробовать бесплатный пробный урок?"
        dialogue.inspections[invite] = "trial"
        monkeypatch.setattr(
            onboarding,
            "OFFER",
            invite,
        )
        offer = send(api, "1", onboarding.GOAL, acknowledge=delivered)
        assert facts(dialogue)["step"] == "offer_trial"
        assert not core.commands
        answer = send(api, "2", reply.splitlines() if "\n" in reply else reply)
        assert db.execute(
            "SELECT trial_decision FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ("consented" if consented else None,)
        if not consented:
            assert facts(dialogue)["trial"] == ("offered" if delivered else "intro")
            expected = "offered" if delivered else "offer_trial"
            if reply.endswith("?"):
                expected = "reply"
            assert facts(dialogue)["step"] == expected
        else:
            assert {t["function"]["name"] for t in dialogue.requests[-2]["tools"]} == {
                "save_goal",
                "record_profile",
            }
            assert db.execute(
                "SELECT onboarding_version FROM agent.conversations"
            ).fetchone() == (1,)
        assert {
            t["function"]["name"] for t in dialogue.requests[-1].get("tools", [])
        } == ({"schedule_trial_lesson"} if booked else set())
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
    dialogue.readings[text] = {"trial_intent": "decline", "trial_quote": text}
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        assert facts(dialogue)["step"] == "offer_trial"
        pause = send(api, "2", text)
        assert {t["function"]["name"] for t in dialogue.requests[-2]["tools"]} == {
            "save_goal",
            "record_profile",
        }
        assert "?" not in pause
    with application(core, dialogue) as api:
        assert send(api, "3", "/start") == pause
    assert core.calls == ["register", "write", "release"]


def test_formal_invitation_can_be_declined_without_switching_to_informal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    core = profile_ready_for_trial()
    goal = "Здравствуйте, английский нужен для работы."
    refusal = "Спасибо, пока не хочу."
    dialogue = Dialogue(
        {goal: "work"},
        reports={refusal: {"trial_intent": "decline", "trial_quote": refusal}},
    )
    invitation = "Хотите на бесплатный пробный урок?"
    dialogue.inspections[invitation] = "trial"
    monkeypatch.setattr(onboarding, "OFFER", invitation)
    with application(core, dialogue) as api:
        assert send(api, "1", goal) == invitation
        assert send(api, "2", refusal) == "Хорошо, отложим."
    with application(core, dialogue) as api:
        assert send(api, "3", "/start") == "Хорошо, отложим."


def test_detail_after_invitation_keeps_the_offer_open_until_consent(
    db: psycopg.Connection,
) -> None:
    core = profile_ready_for_trial()
    detail = "Мне важно объяснять решения без переводчика"
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            detail: {"desired_result": detail},
            "Да": {"trial_intent": "accept", "trial_quote": "Да"},
        },
    )
    dialogue.inspections[onboarding.REPLY] = "continuation"
    with application(core, dialogue) as api:
        assert send(api, "1", "для работы") == onboarding.OFFER
        assert "?" not in send(api, "2", detail)
        assert core.profile["desired_result"] == detail
        assert facts(dialogue)["trial"] == "offered"
        assert db.execute(
            "SELECT asked_topics,trial_decision FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ([], None)
    with application(core, dialogue) as api:
        send(api, "3", "Да")
        assert facts(dialogue)["step"] == "schedule_trial"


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


def test_explicit_trial_request_requires_extraction_and_supporting_quote() -> None:
    core = ProfileAPI()
    request = "Сразу на пробный"
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={request: {"trial_intent": "request", "trial_quote": "чужие слова"}},
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", request)
        assert {t["function"]["name"] for t in dialogue.requests[-2]["tools"]} == {
            "save_goal",
            "record_profile",
        }
        assert facts(dialogue)["trial"] == "intro"
        dialogue.reports[request] = {"trial_intent": "request", "trial_quote": request}
        send(api, "3", request)
        assert facts(dialogue)["step"] == "schedule_trial"
    assert core.calls == ["register", "write", "release"]


def test_direct_request_cannot_be_ignored_or_fabricate_consent() -> None:
    core = ProfileAPI()
    dialogue = Dialogue({"для работы": "work"})
    dialogue.readings["Сразу на пробный"] = {
        "trial_intent": "request",
        "trial_quote": "Сразу на пробный",
    }
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        assert "Не удалось подтвердить" in send(api, "2", "Сразу на пробный")
        send(api, "3", "/start")
        assert facts(dialogue)["trial"] == "intro"
        assert facts(dialogue)["questions"] == {"level": "asked"}


@pytest.mark.parametrize(
    "text", ["Сразу на пробный?", "Не хочу на пробный", "Если захочу на пробный", "Да"]
)
def test_a_non_request_before_an_offer_does_not_authorize_scheduling(text: str) -> None:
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
    dialogue.readings["А я с человеком разговариваю или с ИИ?"] = {"act": "question"}
    if text == "Хочу на пробный":
        dialogue.readings[text] = {"trial_intent": "request"}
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


PRACTICE_INVITATIONS = [
    "Давай на бесплатном пробном уроке попробуем потренироваться возражать поставщикам по срокам на английском?",
    "Хочешь на бесплатном пробном уроке вместе попробовать немного поговорить по-английски?",
    "Хочешь на бесплатном пробном уроке потренировать, как вслух поменять заказ в кафе?",
    "Хочешь на бесплатном пробном уроке вместе потренироваться начинать планёрку по-английски?",
    "Хочешь на бесплатном пробном уроке вместе потренировать разговорный английский для работы?",
    "Хочешь на бесплатном пробном уроке потренировать понимание ответов кассира?",
    "На бесплатном пробном уроке попробуем отвечать на звонке без текста — хочешь?",
]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "Хочешь на бесплатном пробном уроке попробовать вслух поменять заказ в ресторане?",
            True,
        ),
        (
            "Давай на бесплатном пробном уроке вместе потренируемся возражать поставщикам по срокам и подберём нужные фразы?",
            True,
        ),
        (
            "Давай на бесплатном пробном уроке попробуем вместе потренировать разговорный английский для работы?",
            True,
        ),
        (
            "Давай на бесплатном пробном уроке потренируем понимание ответов кассира?",
            True,
        ),
        (
            "На бесплатном пробном уроке попробуем вместе отвечать на звонке без текста?",
            True,
        ),
        ("На бесплатном пробном уроке попробуем узнать цену?", False),
        ("На бесплатном пробном уроке попробуем завтра?", False),
        ("Хочешь на бесплатном пробном уроке попробовать узнать дату?", False),
        ("Давай на бесплатном пробном уроке потренируемся в субботу?", False),
        ("Давай на бесплатном пробном уроке потренируемся, а потом решишь?", False),
        (
            "Учту твой уровень A2. Хочешь потренировать разговорную речь на бесплатном пробном уроке?",
            True,
        ),
        ("Хочешь узнать, как говорить на бесплатном пробном уроке?", False),
        (
            "Хочешь потренировать рассказ до встречи или на бесплатном пробном уроке?",
            False,
        ),
        ("Хочешь поговорить о цене на бесплатном пробном уроке?", False),
        (
            "Хочешь на бесплатном пробном уроке потренировать короткие ответы для A2?",
            True,
        ),
        (
            "Хочешь на бесплатном пробном уроке потренировать короткие ответы в 12?",
            False,
        ),
        *((question, True) for question in PRACTICE_INVITATIONS),
        ("Хочешь узнать, как проходит пробный урок?", False),
        ("На пробном уроке тебе было бы проще читать или говорить?", False),
        ("Сколько стоит пробный урок?", False),
        ("Когда удобно встретиться на пробном уроке?", False),
        ("На бесплатном пробном уроке удобнее вечером?", False),
        ("Хочешь на бесплатном пробном уроке узнать цену подписки?", False),
        ("Хочешь на бесплатном пробном уроке поговорить о цене?", False),
        ("Хочешь на бесплатном пробном уроке потренироваться в понедельник?", False),
        (
            "Хочешь на бесплатном пробном уроке потренироваться, если будет время?",
            False,
        ),
        ("Хочешь на бесплатном пробном уроке потренироваться — тебе удобно?", False),
        ("Хочешь на бесплатном пробном уроке потренироваться или пока нет?", False),
        ("Хочешь на бесплатном пробном уроке потренироваться завтра в 19:00?", False),
        (
            "Клиент спросил: «Хочешь на бесплатном пробном уроке потренировать ответ?»",
            False,
        ),
        (
            "Как ответить, если спросят: хочешь на бесплатном пробном уроке потренировать ответ?",
            False,
        ),
    ],
)
def test_short_acceptance_depends_on_delivered_practice_invitation(
    db: psycopg.Connection,
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    expected: bool,
) -> None:
    core = profile_ready_for_trial()
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={"Да": {"trial_intent": "accept", "trial_quote": "Да"}},
    )
    with monkeypatch.context() as patch:
        dialogue.inspections[question] = "trial_practice" if expected else "other"
        patch.setattr(onboarding, "OFFER", question)
        with application(core, dialogue) as api:
            assert send(api, "1", "для работы") == question
            assert db.execute(
                "SELECT asked_topics FROM agent.text_turns WHERE request_id='1'"
            ).fetchone() == (["trial_practice"] if expected else [],)
    with application(core, dialogue) as api:
        send(api, "2", "Да")
        assert facts(dialogue)["step"] == (
            "schedule_trial" if expected else "offer_trial"
        )
        assert db.execute(
            "SELECT trial_decision FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ("consented" if expected else None,)


@pytest.mark.parametrize(
    "event", ["no_ack", "legacy", "changed", "wrong_action", "declined"]
)
def test_practice_invitation_requires_matching_receipt_and_action(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    core = profile_ready_for_trial()
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            "Да": {"trial_intent": "accept", "trial_quote": "Да"},
            "Нет, спасибо": {"trial_intent": "decline", "trial_quote": "Нет"},
        },
    )
    with monkeypatch.context() as patch:
        dialogue.inspections[PRACTICE_INVITATIONS[0]] = "trial_practice"
        patch.setattr(onboarding, "OFFER", PRACTICE_INVITATIONS[0])
        with application(core, dialogue) as api:
            send(api, "1", "для работы", acknowledge=event != "no_ack")
        if event in ("legacy", "wrong_action"):
            db.execute(
                "UPDATE agent.text_turns SET asked_topics=%s WHERE request_id='1'",
                (["trial" if event == "legacy" else "strength"],),
            )
        elif event == "changed":
            db.execute(
                "UPDATE agent.messages SET body='Сколько стоит пробный урок?' WHERE role='assistant'"
            )
        elif event == "declined":
            with application(core, dialogue) as api:
                send(api, "2", "Нет, спасибо")
                assert db.execute(
                    "SELECT trial_decision FROM agent.text_turns WHERE request_id='2'"
                ).fetchone() == ("declined",)
    with application(core, dialogue) as api:
        send(api, "3", "Да")
        assert facts(dialogue)["step"] == (
            "declined" if event == "declined" else "offer_trial"
        )
        assert db.execute(
            "SELECT trial_decision FROM agent.text_turns WHERE request_id='3'"
        ).fetchone() == (None,)


def test_refusal_during_a_pause_keeps_the_pause_and_has_a_short_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    core = profile_ready_for_trial()
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            "Нет, позже": {"trial_intent": "decline", "trial_quote": "Нет, позже"},
            "Не хочу упражнений, хочу на пробный урок": {
                "trial_intent": "request",
                "trial_quote": "хочу на пробный урок",
            },
        },
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        pause = send(api, "2", "Нет, позже")
    with application(core, dialogue) as api:
        with monkeypatch.context() as response:
            response.setattr(onboarding, "DECLINED", "Хорошо, не будем.")
            assert (
                send(api, "3", "Не хочу начинать репетицию в чате.")
                == "Хорошо, не будем."
            )
        assert send(api, "4", "/start") == pause
        assert (
            send(api, "5", "Не хочу пока обсуждать это. А потом можно?")
            != "Хорошо, не будем."
        )
        history = [
            item.get("content")
            for item in dialogue.requests[-1]["messages"]
            if item["role"] == "assistant"
        ]
        assert "Хорошо, не будем." in history
        assert "Поняла. посторонний" not in history
        send(api, "6", "Не хочу упражнений, хочу на пробный урок")
        assert facts(dialogue)["step"] == "schedule_trial"


@pytest.mark.parametrize(
    ("text", "stop"),
    [
        (
            "Стоп, открыла письмо с курсов. У меня A2, это следующая группа на B1.",
            False,
        ),
        ("Стоп, открыла сертификат. У меня A2. Больше не задавай вопросов.", True),
        ("Стоп, я перепутал. Мой уровень A2.", False),
        ("Стоп, у меня A2.", False),
        ("Стоп, я перепроверила сертификат. Мой уровень A2, а цель B1.", False),
        ("Стоп, у меня А2, а цель B1.", False),
        ("Стоп, у меня A2, а хватит уже про B1.", True),
        ("Стоп, я проверил сообщение. У меня A2, а про B1 не спрашивай.", True),
        ("Стоп, вопросов больше не надо. У меня A2.", True),
        ("Стоп, открыла письмо. У меня A2. Больше не спрашивай.", True),
        ("Стоп, у меня A2, хватит вопросов.", True),
        ("Стоп. У меня A2.", True),
        ("Стоп! Исправь уровень на A2.", True),
    ],
)
def test_level_correction_respects_an_explicit_stop(
    text: str, stop: bool, db: psycopg.Connection
) -> None:
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = "B1"
    quote = (
        "Стоп, открыла сертификат. Больше не задавай вопросов."
        if "открыла сертификат" in text
        else "Стоп"
    )
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={text: {"level": "A2", "trial_intent": "stop", "trial_quote": quote}},
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        dialogue.readings[text] = {
            "trial_intent": "stop" if stop else None,
            "trial_quote": text if stop else None,
            "level_quote": "А2" if "А2" in text else "A2",
        }
        reply = send(api, "2", text)
        assert core.profile["self_reported_cefr"] == "A2"
        assert db.execute(
            "SELECT trial_decision FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ("stopped" if stop else None,)
        if stop:
            assert "?" not in reply
    with application(core, dialogue) as api:
        resumed = send(api, "3", "/start")
        if stop:
            assert resumed == reply
        else:
            assert facts(dialogue)["trial"] == "intro"
            assert facts(dialogue)["self_reported_cefr"] == "A2"


@pytest.mark.parametrize(
    ("suffix", "intent", "decision"),
    [
        ("", "decline", "declined"),
        (". Остановись.", "stop", "stopped"),
        (". Остановись.", "decline", "stopped"),
        (". Стоп.", "decline", "stopped"),
        (". Не пиши больше.", "decline", "stopped"),
    ],
)
def test_decline_can_include_a_request_for_phrases(
    db: psycopg.Connection,
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
    intent: str,
    decision: str,
) -> None:
    core = profile_ready_for_trial()
    refusal = "пробный урок не хочу, спасибо"
    request = "мне бы пока пару фраз, чтоб тоже можно было отшутиться"
    text = refusal + ". " + request + suffix
    dialogue = Dialogue(
        {"для общения": "everyday"},
        reports={
            text: {
                "trial_intent": intent,
                "trial_quote": "Остановись" if intent == "stop" else refusal,
                "desired_result": request,
            }
        },
    )
    phrases = "Можно ответить «Good one!» или «You got me!». Хочешь на пробный урок?"
    dialogue.inspections[phrases] = "trial"
    dialogue.readings[text] = {
        "trial_intent": "stop" if suffix else "decline",
        "trial_quote": suffix or refusal,
    }
    monkeypatch.setattr(onboarding, "DECLINED", phrases)
    with application(core, dialogue) as api:
        send(api, "1", "для общения")
        answer = send(api, "2", text)
        assert (
            "пробный" not in answer and "?" not in answer and "Good one" not in answer
        )
        assert db.execute(
            "SELECT asked_topics,trial_decision FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ([], decision)
    monkeypatch.setattr(onboarding, "DECLINED", "Хорошо, отложим.")
    with application(core, dialogue) as api:
        previous_calls = len(dialogue.requests)
        pause = send(api, "3", "/start")
        assert len(dialogue.requests) == previous_calls + 1
        assert not dialogue.requests[-1].get("response_format")
        assert pause == (
            "Хорошо, остановимся здесь."
            if decision == "stopped"
            else "Хорошо, отложим."
        )


@pytest.mark.parametrize(
    ("draft", "acknowledged", "consent"),
    [
        (
            "Сравним *May I call?* с просьбой перезвонить. Хотите на пробный урок?",
            True,
            False,
        ),
        (
            "Какие трудности в английском чувствуешь сейчас? Хочешь попробовать бесплатный пробный урок?",
            True,
            False,
        ),
        ("Потренируем звонок на A2. Хотите на бесплатный пробный урок?", True, True),
        ("Потренируем звонок на A2. Хотите на бесплатный пробный урок?", False, False),
        ("Хотите узнать, как проходит бесплатный пробный урок?", True, False),
        ("Фраза «May I call?» подойдёт. Хотите на пробный урок?", True, False),
    ],
)
def test_example_and_offer_need_a_single_clear_question(
    db: psycopg.Connection,
    monkeypatch: pytest.MonkeyPatch,
    draft: str,
    acknowledged: bool,
    consent: bool,
) -> None:
    core = profile_ready_for_trial()
    monkeypatch.setattr(onboarding, "OFFER", draft)
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={"Да": {"trial_intent": "accept", "trial_quote": "Да"}},
    )
    with application(core, dialogue) as api:
        dialogue.inspections[draft] = (
            "trial"
            if draft == "Потренируем звонок на A2. Хотите на бесплатный пробный урок?"
            else "other"
        )
        answer = send(api, "1", "для работы", acknowledge=acknowledged)
        assert answer == draft
        assert len(dialogue.requests) == 2
        assert len(core.writes) == 1
        assert not dialogue.requests[-1].get("tools")
    with application(core, dialogue) as api:
        send(api, "2", "Да")
        assert facts(dialogue)["step"] == (
            "schedule_trial" if consent else "offer_trial"
        )
        assert db.execute(
            "SELECT trial_decision FROM agent.text_turns WHERE request_id='2'"
        ).fetchone() == ("consented" if consent else None,)


@pytest.mark.parametrize(
    "event", ["accepted", "unknown", "different_question", "no_ack", "declined"]
)
def test_family_invitation_after_restart(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    core = profile_ready_for_trial()
    invitation = (
        "Давай попробуем на пробном уроке? Минут 20 пообщаемся голосом на английском."
    )
    correction = "Могу не перебивать на пробном уроке и рассказать об ошибках в конце. Вам так удобнее?"
    dialogue = Dialogue(
        {"для семьи": "everyday"},
        reports={
            "да": {"trial_intent": "accept", "trial_quote": "да"},
            "нет, позже": {"trial_intent": "decline", "trial_quote": "нет, позже"},
        },
    )
    dialogue.inspections[invitation] = "trial"
    monkeypatch.setattr(onboarding, "OFFER", invitation)
    dialogue.inspections[correction] = "other"
    dialogue.readings["А вы будете меня поправлять?"] = {"act": "question"}
    monkeypatch.setattr(onboarding, "REPLY", correction)
    with application(core, dialogue) as api:
        assert (
            send(api, "1", "для семьи", acknowledge=event not in ("unknown", "no_ack"))
            == invitation
        )
        if event == "unknown":
            receipt = accepted(api.get(URL + "/1").json())
            assert (
                api.post(
                    ACK,
                    json=receipt | {"outcome": "unknown", "external_message_id": None},
                ).status_code
                == 200
            )
        if event == "different_question":
            assert send(api, "2", "А вы будете меня поправлять?") == correction
        if event == "declined":
            assert "?" not in send(api, "2", "нет, позже")
    with application(core, dialogue) as api:
        reply = send(api, "3", "да")
        count = len(dialogue.requests)
        assert send(api, "3", "да") == reply
        assert len(dialogue.requests) == count
        assert ("часовом поясе" in reply) == (event == "accepted")
        prompt = dialogue.requests[-1]["messages"][0]["content"]
        assert ("Согласие на пробный урок не получено" in prompt) == (
            event in ("different_question", "unknown", "no_ack")
        )
        assert db.execute(
            "SELECT trial_decision,trial_operation_id FROM agent.text_turns WHERE request_id='3'"
        ).fetchone() == ("consented" if event == "accepted" else None, None)
    assert len(core.writes) == 1 and not core.patches


def test_trial_format_question_cannot_replace_the_goal() -> None:
    question = "А могу прислать свои макеты и потренировать презентацию на пробном?"
    quote = "потренировать презентацию на пробном"
    dialogue = Dialogue(
        {"для учёбы": "study"},
        reports={
            question: {
                "category": "study",
                "goal_quote": quote,
                "desired_result": quote,
            }
        },
    )
    core = ProfileAPI()
    dialogue.readings[question] = {
        "act": "question",
        "rejected": ["goal", "desired_result"],
    }
    with application(core, dialogue) as api:
        send(api, "1", "для учёбы")
        send(api, "2", question)
    assert len(core.writes) == 1 and not core.patches
    assert facts(dialogue)["goal"] == "для учёбы"


def test_goal_in_a_request_for_a_trial_is_still_a_goal() -> None:
    text = "Мне для работы, можно на пробный?"
    dialogue = Dialogue(
        reports={text: {"category": "work", "goal_quote": "для работы"}}
    )
    core = ProfileAPI()
    with application(core, dialogue) as api:
        send(api, "1", text)
    assert len(core.writes) == 1
    assert facts(dialogue)["goal_category"] == "work"


@pytest.mark.parametrize(
    "extra",
    [
        {"trial_decision": "consented"},
        {"trial_intent": "booked"},
        {"schedule": {"clock": 7}},
        {"level": 2},
    ],
)
def test_invalid_extraction_cannot_commit_even_a_valid_goal(
    db: psycopg.Connection, extra: dict[str, object]
) -> None:
    text = "Мне для работы"
    dialogue = Dialogue(
        reports={text: {"category": "work", "goal_quote": text, **extra}}
    )
    core = ProfileAPI()
    with application(core, dialogue) as api:
        assert "Не удалось подтвердить" in send(api, "1", text)
    assert len(dialogue.requests) == 1
    assert not core.writes and not core.patches
    assert db.execute(
        "SELECT trial_decision, trial_operation_id FROM agent.text_turns WHERE request_id='1'"
    ).fetchone() == (None, None)
