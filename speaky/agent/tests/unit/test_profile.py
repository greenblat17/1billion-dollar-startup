from dataclasses import asdict

import pytest

from speaky_agent.domain.history import HistoryItem, Question
from speaky_agent.domain.profile import (
    Observation,
    Profile,
    SelfAssessment,
    StudentContext,
    profile_changes,
)
from speaky_agent.runtimes.livekit.onboarding import Facts, ReportedSkill

from .dialogue import state_for


@pytest.mark.parametrize(
    ("text", "level", "expected"),
    [
        ("У меня английский с нуля", "from_scratch", "from_scratch"),
        ("Мой уровень c2", "C2", "C2"),
        ("Закончила курс, сейчас примерно а2", "A2", "A2"),
        ("У меня В1, хочу B2", "B1", "B1"),
        ("У меня В1, хочу B2", "B2", None),
        ("Хочу дойти до С1", "C1", None),
        ("Моя цель — В2", "B2", None),
        ("У сестры А2, у меня B1", "A2", None),
        ("У сестры А2, у меня B1", "B1", "B1"),
        ("Сейчас С1", "C1", "C1"),
        ("У меня В1", "B2", None),
        ("Группа А12", "A1", None),
        ("I speak English", "A1", None),
        ("Мне трудно", "from_scratch", None),
    ],
)
def test_level_requires_an_explicit_report(
    text: str, level: SelfAssessment, expected: str | None
) -> None:
    changes = profile_changes(
        Profile(None, None),
        text,
        level=level,
        level_quote={
            "У меня английский с нуля": "с нуля",
            "Мой уровень c2": "c2",
            "Закончила курс, сейчас примерно а2": "а2",
            "У меня В1, хочу B2": "В1",
            "У сестры А2, у меня B1": "B1",
            "Сейчас С1": "С1",
            "Группа А12": "А12",
            "У меня В1": "В1",
        }.get(text),
        experience=None,
        skills=[],
        corrections=[],
        outcomes={},
    )
    assert changes == ({"self_reported_cefr": expected} if expected else {})


def test_self_assessment_keeps_the_experience_quote_and_computed_level() -> None:
    profile = Profile("B1", "для работы")
    text = "Занималась в группе А2, у меня сейчас А2"
    changes = profile_changes(
        profile,
        text,
        level="A2",
        level_quote="А2",
        experience="Занималась в группе А2",
        skills=[],
        corrections=[],
        outcomes={},
    )
    assert changes == {
        "experience": "Занималась в группе А2",
        "self_reported_cefr": "A2",
    }
    assert profile.level == "B1"


def test_skill_correction_keeps_other_observations_and_rejects_invented_quotes() -> (
    None
):
    easy = Observation("grammar", "strength", "Знаю правила")
    old = Observation("grammar", "weakness", "Забываю времена")
    other = Observation("vocabulary", "weakness", "Путаю слова")
    new = Observation("grammar", "strength", "Времена уже даются легко")
    invented = Observation("listening", "strength", "понимаю хорошо")
    profile = Profile(None, "для работы", self_reported_skills=(easy, old, other))
    changes = profile_changes(
        profile,
        "Времена уже даются легко",
        level=None,
        experience="учил в школе",
        skills=[new, new, invented],
        corrections=[old, other],
        outcomes={},
    )
    assert changes == {
        "self_reported_skills": [asdict(easy), asdict(other), asdict(new)]
    }


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Уровень не знаю. Можно без этого?", "unknown"),
        ("Не хочу оценивать свой уровень.", "declined"),
        ("I won't guess my level.", "declined"),
        ("Уровень B1. Про сроки гадать не буду.", None),
        ("Не буду гадать, сколько стоит урок.", None),
        ("Уровень не знаю у коллеги.", None),
        ("Не хочу оценивать уровень коллег.", None),
    ],
)
def test_level_skip_requires_a_scoped_answer(text: str, expected: str | None) -> None:
    reading = {
        "Уровень не знаю. Можно без этого?": {
            "unknown": ["level"],
            "skip_quote": "Уровень не знаю",
        },
        "Не хочу оценивать свой уровень.": {
            "declined": ["level"],
            "skip_quote": "Не хочу оценивать свой уровень",
        },
        "I won't guess my level.": {
            "declined": ["level"],
            "skip_quote": "I won't guess my level",
        },
    }
    state = state_for(text, **reading.get(text, {}))
    _, answer = state.answer(Facts())
    assert answer.outcomes.get("level") == expected


@pytest.mark.parametrize(
    ("reported", "expected"),
    [
        ("«поменять заказ вслух не могу»", "поменять заказ вслух не могу"),
        ('"Поменять заказ вслух не могу"', "поменять заказ вслух не могу"),
        ("“поменять заказ вслух не могу”", "поменять заказ вслух не могу"),
        ("«поменять заказ вслух не могу", None),
        ('«поменять заказ вслух не могу"', None),
        ("«очень трудно говорить»", None),
        ("«»", None),
    ],
)
def test_skill_may_quote_verbatim_words_but_may_not_invent_them(
    reported: str,
    expected: str | None,
) -> None:
    text = "В меню всё понятно. А поменять заказ вслух не могу."
    state = state_for(text)

    def report(description: str) -> Facts:
        return Facts(
            skills=[
                ReportedSkill(
                    skill="speaking", assessment="weakness", description=description
                )
            ]
        )

    candidate = report(reported)
    assert state.needs_quotes(candidate)
    assert not state.answer(candidate)[1].changes
    if expected is not None:
        repaired = report("Поменять заказ вслух не могу")
        assert repaired.skill_labels == candidate.skill_labels
        assert not state.needs_quotes(repaired)
        assert state.answer(repaired)[1].changes == {
            "self_reported_skills": [
                asdict(Observation("speaking", "weakness", expected))
            ]
        }


@pytest.mark.parametrize(
    ("text", "reported", "supported"),
    [
        ("В меню всё понятно.", "В меню всё понятно", False),
        ("В меню всё понятно.", "всё понятно", False),
        (
            "В меню всё понятно. А поменять заказ вслух не могу.",
            "В меню всё понятно.",
            False,
        ),
        ("В меню всё понятно. А поменять заказ вслух не могу.", "всё понятно.", False),
        ("Слушаю плохо. В письме всё ясно.", "В письме всё ясно.", False),
        ("Письменное сообщение понимаю.", "понимаю", False),
        ("В переписке разбираюсь.", "В переписке разбираюсь", False),
        ("I understand the written message.", "understand the written message", False),
        (
            "Хорошо понимаю устный рассказ о меню.",
            "понимаю устный рассказ о меню",
            True,
        ),
        ("Официант рассказывает про меню, я понимаю.", "я понимаю", True),
        ("Понимаю голосовые сообщения.", "Понимаю голосовые сообщения", True),
        ("Текст читать сложно, а на слух легко.", "на слух легко", True),
        (
            "Понимать пока проще. Отвечать без текста очень трудно.",
            "Понимать пока проще.",
            True,
        ),
        ("Понимаю.", "Понимаю", False),
        ("Я понимаю!", "понимаю", False),
        ("Понимаю хорошо.", "Понимаю хорошо", True),
        ("Читаю легко но говорить сложно.", "Читаю легко", False),
        ("Подкасты понимаю без текста.", "Подкасты понимаю без текста", True),
        ("Понимаю, что официант говорит о меню.", "что официант говорит о меню", True),
        ("Понимаю, но трудно говорить.", "Понимаю", True),
    ],
)
def test_listening_evidence_distinguishes_spoken_and_written_context(
    text: str, reported: str, supported: bool
) -> None:
    state = state_for(text, rejected_skills=[] if supported else [0])
    _, answer = state.answer(
        Facts(
            skills=[
                ReportedSkill(
                    skill="listening", assessment="strength", description=reported
                )
            ]
        )
    )
    assert bool(answer.changes) is supported


@pytest.mark.parametrize(
    "reply",
    [
        "Не хочу обсуждать навыки?",
        "Не хочу обсуждать навыки коллег.",
        "Не хочу обсуждать пробный урок.",
        "Не хочу обсуждать навыки, но могу рассказать об опыте.",
        "Я не говорил «не хочу обсуждать навыки».",
    ],
)
def test_missing_quote_does_not_turn_other_answers_into_skill_refusal(
    reply: str,
) -> None:
    _, answer = state_for(reply).answer(Facts(declined=["weakness"]))
    assert not answer.outcomes


def test_declining_skills_preserves_reported_strength_and_other_topics() -> None:
    text = "Я не хочу обсуждать свои навыки!"
    state = state_for(text, declined=["weakness"], skip_quote=text)
    state.events.update({"strength": "answered", "experience": "asked"})
    _, answer = state.answer(Facts())
    assert answer.outcomes == {"weakness": "declined"}


@pytest.mark.parametrize(
    ("answer", "reply", "acknowledgement"),
    [
        ("Я ИИ.", "Ясно!", True),
        ("Я ИИ.", "Понятно. Трудно говорить.", False),
        ("Я ИИ.", "Да, я B1.", False),
        ("Я ИИ. А ты?", "Да.", False),
        ("Я ИИ.", "Понятно?", False),
    ],
)
def test_acknowledgement_does_not_hide_new_facts_or_answers(
    answer: str, reply: str, acknowledgement: bool
) -> None:
    state = state_for(reply, act="acknowledgement" if acknowledgement else "ordinary")
    state.events["weakness"] = "asked"
    state.context = StudentContext(
        state.profile, (HistoryItem("user", "Ты ИИ?"), HistoryItem("assistant", answer))
    )
    assert state.step == (("weakness",) if acknowledgement else ("strength",))


@pytest.mark.parametrize(
    "speech", ["не могу подобрать слова", "когда выступаю, не могу подобрать слова"]
)
def test_word_retrieval_while_speaking_is_not_two_separate_observations(
    speech: str,
) -> None:
    speaking = Observation("speaking", "weakness", speech)
    duplicate = Observation("vocabulary", "weakness", "не могу подобрать слова")
    vocabulary = Observation("vocabulary", "weakness", "забываю названия")
    changes = profile_changes(
        Profile(None, "для работы"),
        "На собраниях, когда выступаю, не могу подобрать слова и забываю названия",
        level=None,
        experience=None,
        skills=[duplicate, speaking, vocabulary],
        corrections=[],
        outcomes={},
    )
    assert changes == {"self_reported_skills": [asdict(speaking), asdict(vocabulary)]}


@pytest.mark.parametrize(
    ("text", "quote", "expected"),
    [
        ("Хочу подтянуть аудирование", "Хочу подтянуть аудирование", None),
        ("Хочу подтянуть аудирование", "подтянуть аудирование", None),
        ("Хочу подтянуть аудирование", "аудирование", None),
        ("I want to improve my listening", "my listening", None),
        (
            "Хочу подтянуть аудирование, потому что экзамен через месяц",
            "аудирование",
            None,
        ),
        (
            "Хочу подтянуть аудирование. А ещё теряю ключи",
            "хочу подтянуть аудирование",
            None,
        ),
        ("Хочу подтянуть аудирование, потому что теряю ключи", "аудирование", None),
        (
            "Хочу подтянуть аудирование, потому что теряю нить лекции",
            "хочу подтянуть аудирование",
            "теряю нить лекции",
        ),
        (
            "Хочу подтянуть аудирование, потому что теряю нить лекции",
            "аудирование",
            "теряю нить лекции",
        ),
        (
            "Хочу подтянуть аудирование, потому что теряю нить лекции",
            "теряю нить лекции",
            "теряю нить лекции",
        ),
        (
            "Хочу подтянуть аудирование, потому что теряю нить лекции",
            "хочу подтянуть аудирование, потому что теряю нить лекции",
            "теряю нить лекции",
        ),
        (
            "Хочу подтянуть аудирование, потому что уже не теряю нить лекции",
            "аудирование",
            None,
        ),
        (
            "Хочу улучшить речь. Не понимаю собеседника на слух",
            "не понимаю собеседника на слух",
            "Не понимаю собеседника на слух",
        ),
    ],
)
def test_a_learning_goal_is_not_a_skill_assessment(
    text: str, quote: str, expected: str | None
) -> None:
    candidates = [
        ReportedSkill(skill="listening", assessment="weakness", description=quote)
    ]
    # Only the independently grounded difficulty survives a rejected goal quotation.
    rejected = [0]
    if text == "Хочу подтянуть аудирование, потому что теряю нить лекции":
        candidates.append(
            ReportedSkill(
                skill="listening",
                assessment="weakness",
                description="теряю нить лекции",
            )
        )
    elif text == "Хочу улучшить речь. Не понимаю собеседника на слух":
        rejected = []
    state = state_for(text, rejected_skills=rejected)
    _, answer = state.answer(Facts(skills=candidates))
    changes = answer.changes
    if expected is None:
        assert not changes
    else:
        assert changes == {
            "self_reported_skills": [
                asdict(Observation("listening", "weakness", expected))
            ]
        }


def test_wanting_to_improve_is_not_evidence_of_strength_either() -> None:
    state = state_for("Хочу подтянуть аудирование", rejected_skills=[0])
    _, answer = state.answer(
        Facts(
            skills=[
                ReportedSkill(
                    skill="listening", assessment="strength", description="аудирование"
                )
            ]
        )
    )
    assert not answer.changes


def test_a_loss_interrupts_an_old_invitation_even_without_a_new_question() -> None:
    context = StudentContext(
        Profile(None, "для общения"),
        (
            HistoryItem(
                "assistant", "Хочешь на пробный урок?", question=Question("trial")
            ),
            HistoryItem("user", "Мама моей подруги скончалась."),
            HistoryItem("assistant", "Мне очень жаль."),
        ),
        trial="offered",
    )
    assert not context.can_accept_short_reply
    assert context.last_question is None
