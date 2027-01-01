import pytest

from speaky_agent.domain.profile import TrialIntent, TrialState, trial_decision


@pytest.mark.parametrize(
    ("state", "intent"),
    [("intro", "request"), ("offered", "request"), ("offered", "accept")],
)
@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("Пока A2. А сколько длится пробный?", "пробный"),
        ("Сколько стоит пробный урок?", "Сколько стоит пробный урок?"),
        ("Хочу узнать, как записаться на пробный", "записаться на пробный"),
        ("Пробный длится 20 минут?", "Пробный"),
        ("Как проходит пробный?", "проходит пробный"),
        ("Он бесплатный?", "бесплатный"),
        ("Пробный на 20 минут?", "пробный"),
        ("Надо ли платить за пробный?", "платить за пробный"),
        ("Is the trial 20 minutes?", "the trial"),
        ("Is there a free trial?", "free trial"),
        ("Хочу узнать продолжительность пробного", "Хочу"),
        ("Можно узнать цену пробного урока?", "Можно"),
        ("Пробный пока не хочу.", "хочу"),
        ("Я A2. А сколько длится пробный?", "Я A2"),
        ("Я не хочу на пробный", "хочу на пробный"),
        ("Не записывай меня, пожалуйста", "записывай меня"),
        ("Нет, позже", "позже"),
        ("How long is the trial?", "trial"),
        ("How much does a trial cost?", "a trial"),
        ("How do I book a trial?", "book a trial"),
        ("I don’t want to book a trial", "want to book a trial"),
        ("No thanks, not now", "thanks"),
        ("Когда?", "да"),
        ("Можно отменить пробный урок?", "Можно отменить пробный урок?"),
        ("Могу ли я перенести пробный?", "перенести пробный"),
        ("А можно без пробного?", "можно"),
        ("Да, но не сейчас", "Да"),
        ("Да. Нет, передумал.", "Да"),
        ("Хочу говорить, пробный пока под вопросом", "Хочу"),
        (
            "Бывает, всё понимаю, но за стойкой не могу попросить другой номер.",
            "попросить другой номер",
        ),
        ("Да?", "Да"),
        ("Да, завтра в 19:00", "завтра"),
        ("Можно пробный перенести?", "Можно пробный"),
        ("Не могу записаться на пробный", "записаться на пробный"),
        ("I can't book a trial", "book a trial"),
        ("Можно подробнее о пробном?", "Можно подробнее о пробном?"),
        ("Хочу говорить. Пробный бесплатный?", "Хочу говорить. Пробный бесплатный?"),
        ("Как можно записаться на пробный?", "записаться"),
        ("Can you explain the trial?", "Can you explain the trial"),
        ("Хочу говорить по работе", "Хочу"),
        ("Да, знаю свой уровень", "Да, знаю свой уровень"),
        ("I want to know more about the trial", "I want to know more about the trial"),
    ],
)
def test_information_and_refusal_do_not_grant_consent(
    state: TrialState, intent: TrialIntent, text: str, quote: str
) -> None:
    assert (
        trial_decision(
            state,
            text,
            intent,
            quote,
            delivered_invitation="Хочешь на пробный?" if state == "offered" else None,
        )
        is None
    )


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("Я не говорю по-английски. Давайте сразу на пробный!", "сразу на пробный"),
        ("Сразу на пробный", "сразу на пробный"),
        ("Для работы, сразу на пробный, завтра в 7", "сразу на пробный"),
        ("Можно записаться на пробный?", "записаться на пробный"),
        ("Можно сразу на пробный?", "сразу на пробный"),
        ("Хочу сразу на пробный!", "Хочу сразу на пробный"),
        ("Не знаю уровень, сразу на пробный!", "сразу на пробный"),
        ("Хочу попасть на пробное занятие", "Хочу попасть на пробное занятие"),
        ("Запишите меня, пожалуйста, на пробный урок", "Запишите меня"),
        ("Можно мне на бесплатный пробный?", "Можно мне на бесплатный пробный"),
        ("Как раз хочу на пробный!", "хочу на пробный"),
        ("Пробный сколько длится? Запиши меня на пробный.", "Запиши меня на пробный"),
        ("Can I book a trial?", "book a trial"),
        ("Could we do a trial?", "Could we do a trial"),
        ("Could you sign me up for a trial?", "sign me up"),
        ("Мне бы на пробный, пожалуйста", "Мне бы на пробный"),
        ("Давайте на пробный как можно скорее", "Давайте на пробный"),
        ("I’d love a trial lesson", "I’d love a trial lesson"),
        ("Please sign me up for a free trial", "sign me up for a free trial"),
    ],
)
def test_direct_requests_can_be_questions(text: str, quote: str) -> None:
    assert (
        trial_decision("intro", text, "request", quote, requested_lesson_quote=text)
        == "consented"
    )


@pytest.mark.parametrize(
    "text",
    [
        "Да",
        "Yes!",
        "Давай",
        "Sure, let's do it",
        "Да, завтра в 7",
        "Да, завтра в 19:00",
        "Да, давай",
        "Да, хочу",
        "Конечно!",
        "Давай попробуем",
        "Yes, tomorrow at 7",
    ],
)
def test_accept_needs_a_delivered_offer(text: str) -> None:
    assert trial_decision("intro", text, "accept", text) is None
    assert trial_decision("offered", text, "accept", text) is None
    assert (
        trial_decision(
            "offered",
            text,
            "accept",
            text,
            delivered_invitation="Хочешь на пробный?",
            invitation_quote="Хочешь на пробный?",
        )
        == "consented"
    )


def test_decline_still_defers_trial() -> None:
    assert trial_decision("offered", "Нет, позже", "decline", "Нет") == "declined"


@pytest.mark.parametrize(
    "text",
    [
        "Бывает, всё понимаю, но за стойкой не могу попросить другой номер.",
        "Я хочу говорить",
        "Могу попробовать сам",
        "Запиши это",
        "Уровень A2",
        "Да",
        "Please sign me up",
        "Пробный урок",
    ],
)
def test_request_needs_a_trial_and_an_action(text: str) -> None:
    assert trial_decision("intro", text, "request", text) is None


@pytest.mark.parametrize(
    "reply",
    [
        "Не хочу упражнений, сразу на пробный",
        "Не хочу обсуждать, сразу на пробный",
        "Не хочу делать упражнения. Запишите на пробный",
        "Не хочу обсуждать уровень — давайте на пробный",
    ],
)
def test_optional_topic_refusal_allows_separate_request(reply: str) -> None:
    assert (
        trial_decision(
            "intro", reply, "request", reply, requested_lesson_quote="пробный"
        )
        == "consented"
    )


@pytest.mark.parametrize(
    ("reply", "quote"),
    [
        ("Не хочу обсуждать пробный, сразу на пробный", "сразу на пробный"),
        ("Не хочу упражнений и сразу на пробный", "сразу на пробный"),
        ("Не хочу упражнений, не хочу на пробный", "хочу на пробный"),
        ("Не хочу упражнений, сразу на пробный. Нет, позже", "сразу на пробный"),
        ("Не хочу обсуждать, сразу на пробный. Стоп", "сразу на пробный"),
        ("На пробный не хочу, сразу на пробный", "сразу на пробный"),
        ("Не хочу упражнений, сразу на пробный не пойду", "сразу на пробный"),
        ("Не хочу обсуждать, сразу на пробный не буду", "сразу на пробный"),
        ("Да, завтра в 19:00 по Дамаску", "Дамаску"),
        ("Да, завтра в 19:00 по Москве?", "Да"),
        ("Да, завтра в 19:00 по Москве, но не сейчас", "Да"),
        ("Да, завтра в 19:00 по работе", "Да"),
        ("Да, завтра в 19:00 по Москве", "завтра"),
    ],
)
def test_conflicting_or_unrelated_reply(reply: str, quote: str) -> None:
    assert (
        trial_decision(
            "offered", reply, "accept", quote, delivered_invitation="Хочешь на пробный?"
        )
        is None
    )
    assert trial_decision("intro", reply, "request", quote) is None


@pytest.mark.parametrize(
    "reply",
    [
        "Да, завтра в 19:00 по Москве",
        "Да, завтра в 19:00 по Берлину",
        "Да, в 19:00 МСК",
        "Да, завтра в 7 вечера по московскому времени",
        "Да, завтра в 19:00 UTC+3",
        "Да, завтра в 19:00 Europe/Moscow",
        "Yes, tomorrow at 7 pm London time",
    ],
)
def test_zoned_acceptance_requires_offer(reply: str) -> None:
    for quote in (reply, reply.split(",")[0]):
        assert trial_decision("intro", reply, "accept", quote) is None
        assert (
            trial_decision(
                "offered",
                reply,
                "accept",
                quote,
                delivered_invitation="Хочешь на пробный?",
                invitation_quote="Хочешь на пробный?",
            )
            == "consented"
        )


@pytest.mark.parametrize(
    ("text", "quote", "stop"),
    [
        (
            "Стоп, открыла сертификат. У меня A2. Больше не задавай вопросов.",
            "Стоп, открыла сертификат. Больше не задавай вопросов.",
            True,
        ),
        (
            "Посмотрел письмо. Я A2. Не спрашивай больше!",
            "Посмотрел письмо. Не спрашивай больше!",
            True,
        ),
        (
            "Стоп, я A2. Вопросов больше не надо.",
            "Стоп. Вопросов больше не надо.",
            True,
        ),
        ("Стоп, я A2.", "Стоп. Больше не задавай вопросов.", False),
        (
            "У меня A2. «Больше не задавай вопросов».",
            "Стоп. Больше не задавай вопросов.",
            False,
        ),
        (
            "А как сказать: больше не задавай вопросов?",
            "Стоп. Больше не задавай вопросов.",
            False,
        ),
        (
            "Я A2. Больше не задавай вопросов. Ладно, продолжим.",
            "Стоп. Больше не задавай вопросов.",
            False,
        ),
    ],
)
def test_stitched_quote_requires_an_exact_final_stop_sentence(
    text: str, quote: str, stop: bool
) -> None:
    assert trial_decision("intro", text, "stop", quote) is None
    if stop:
        assert trial_decision("intro", text, "stop", text) == "stopped"
    for intent in ("request", "accept", "resume"):
        assert (
            trial_decision(
                "offered",
                text,
                intent,
                quote,
                delivered_invitation="Хочешь на пробный?",
                invitation_quote="Хочешь на пробный?",
            )
            is None
        )


@pytest.mark.parametrize(
    ("text", "quote", "expected"),
    [
        (
            "Пробный урок не хочу, спасибо. Дай фразу.",
            "Пробный урок не хочу, спасибо",
            "declined",
        ),
        ("Не хочу на пробный. Остановись.", "Не хочу на пробный", "stopped"),
        ("Не хочу на пробном читать.", "Не хочу на пробном", None),
        ("На пробный урок не хочу брать текст.", "На пробный урок не хочу", None),
        ("Не хочу упражнений. На пробный согласна.", "Не хочу упражнений", None),
    ],
)
def test_explicit_trial_refusal_overrides_exercise_label(
    text: str, quote: str, expected: str | None
) -> None:
    checked: TrialIntent = "decline_exercise"
    if text == "Пробный урок не хочу, спасибо. Дай фразу.":
        checked = "decline"
    elif text == "Не хочу на пробный. Остановись.":
        checked = "stop"
    assert trial_decision("offered", text, checked, quote) == expected


@pytest.mark.parametrize("intent", ["accept", "request"])
def test_consent_requires_a_real_quote(
    intent: TrialIntent,
) -> None:
    assert (
        trial_decision(
            "offered",
            "Я уточню",
            intent,
            "да",
            requested_lesson_quote="пробный",
            delivered_invitation="Хочешь на пробный?",
            invitation_quote="Хочешь на пробный?",
        )
        is None
    )
