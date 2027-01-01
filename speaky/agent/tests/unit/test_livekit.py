import asyncio
import json
from typing import Literal
from unittest.mock import AsyncMock

import httpx2
import pytest
from livekit.agents import APIConnectionError
from pydantic import SecretStr

from speaky_agent.domain.history import HistoryItem, QuestionTopic
from speaky_agent.domain.ids import MessageID, UpdateID
from speaky_agent.domain.onboarding import Stage
from speaky_agent.domain.profile import NextStep, Profile, StudentContext
from speaky_agent.domain.turn import Batch, Message, Reply
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.runtimes.livekit.onboarding import ReplyCheck
from speaky_agent.runtimes.livekit.session import LiveKit, prepare_reply

from ..provider import Provider


def test_real_livekit_session_with_synthetic_provider() -> None:
    transport = Provider()
    adapter = LiveKit(OpenRouter(SecretStr("synthetic"), "synthetic", 5, 0, transport))
    incoming = Batch(
        messages=(
            Message(
                update_id=UpdateID("1"), message_id=MessageID("2"), text="latest input"
            ),
        ),
    )
    outputs = asyncio.run(
        asyncio.wait_for(
            adapter.generate(
                StudentContext(
                    Profile("B1", "travel"),
                    (HistoryItem("assistant", "accepted reply"),),
                ),
                incoming,
                AsyncMock(restore=AsyncMock(return_value=Stage.GOAL_KNOWN)),
            ),
            15,
        )
    )
    assert outputs == [Reply("new reply")]
    assert transport.closed
    assert len(transport.requests) == 4
    extraction, verification, response, inspection = map(json.loads, transport.requests)
    assert (
        verification["response_format"]
        == inspection["response_format"]
        == {"type": "json_object"}
    )
    assert inspection["messages"][1:] == [{"role": "user", "content": "new reply"}]
    assert {t["function"]["name"] for t in extraction["tools"]} == {
        "save_goal",
        "record_profile",
    }
    assert not response.get("response_format") and not response.get("tools")
    assert all(not m.get("tool_calls") for m in response["messages"])
    assert all(
        value in transport.requests[2]
        for value in (
            "B1",
            "travel",
            "accepted reply",
            "latest input",
            "Telegram принял",
            "Неизвестно, прочитал ли их ученик",
        )
    )


def test_real_session_closes_on_provider_failure() -> None:
    class FailingProvider(Provider):
        async def handle_async_request(
            self, request: httpx2.Request
        ) -> httpx2.Response:
            if request.method == "POST":
                raise httpx2.ConnectError("synthetic outage", request=request)
            return httpx2.Response(200)

    transport = FailingProvider()
    adapter = LiveKit(OpenRouter(SecretStr("synthetic"), "synthetic", 5, 0, transport))
    incoming = Batch(
        messages=(
            Message(
                update_id=UpdateID("1"), message_id=MessageID("2"), text="latest input"
            ),
        ),
    )
    with pytest.raises(APIConnectionError):
        asyncio.run(
            asyncio.wait_for(
                adapter.generate(
                    StudentContext(Profile(None, None), ()),
                    incoming,
                    AsyncMock(restore=AsyncMock(return_value=Stage.ASK_GOAL)),
                ),
                15,
            )
        )
    assert transport.closed


def deliver(
    replies: list[str],
    step: NextStep,
    *,
    answer_only: bool,
    topic: QuestionTopic | Literal["none"] = "none",
    safe: bool = True,
) -> tuple[str, str | None]:
    (draft,) = replies
    check = ReplyCheck(safe=safe, topic=topic, quote=draft if topic != "none" else None)
    parts = prepare_reply(draft, check, step, answer_only=answer_only)
    topics = [part.question.topic for part in parts if part.question]
    assert len(topics) <= 1
    return "\n\n".join(part.text for part in parts), topics[0] if topics else None


@pytest.mark.parametrize("answer_only", [True, False])
@pytest.mark.parametrize(
    "reply",
    [
        "Можно уточнить адрес так: «Which entrance do you mean?»",
        "Попробуй “Could you spell that?” Это просьба назвать по буквам.",
        'Например, "Could you repeat that?"',
    ],
)
def test_quoted_question_is_an_example_not_a_profile_prompt(
    reply: str, answer_only: bool
) -> None:
    assert deliver([reply], ("strength",), answer_only=answer_only) == (
        reply,
        None,
    )


def test_phrasing_example_cannot_be_a_trial_offer() -> None:
    example = "Например, «Would you like a free trial lesson?»"
    assert deliver(
        [example + " Что уже получается?"], "offer_trial", answer_only=False
    ) == (example + " Что уже получается?", None)
    actual = "Что из этого уже получается? Например, слово «order»."
    assert deliver([actual], ("strength",), answer_only=False, topic="strength") == (
        actual,
        "strength",
    )


def test_scheduling_keeps_a_plain_language_request() -> None:
    assert deliver(
        ["Когда тебе удобно: укажи дату, точное время и часовой пояс."],
        "schedule_trial",
        answer_only=False,
    ) == ("Когда тебе удобно: укажи дату, точное время и часовой пояс.", None)


def test_scheduling_preserves_a_targeted_clarification() -> None:
    clarification = "В семь утра или вечера?"
    assert deliver([clarification], "schedule_trial", answer_only=False) == (
        clarification,
        None,
    )


@pytest.mark.parametrize(
    "raw",
    [
        "Можно сказать:\n\n**“Could we try another day? Monday is busy.”**",
        'Например, "Could we meet earlier? I have a train." — «Можно пораньше, у меня поезд».',
        "Скажи: **«Can you show me? I'm lost.»** А что уже получается?",
        "Например, «How about a free trial? It's optional.» Хочешь на пробный?",
        "Скажи **“Can I try?”** — «Можно попробовать?»",
        "Можно так: **Could we try another day?**",
        "Скажи: «Can you help?» — «Простите. Поможете?»",
        "Например:\n- **Can we meet later?** — «Можем попозже?»\n- **Let's wait.**",
        "Лучше «When? Where?»",
    ],
)
def test_complete_example_is_not_a_question_to_the_learner(raw: str) -> None:
    assert deliver([raw], "offer_trial", answer_only=True) == (raw, None)


def test_an_actual_question_before_a_quoted_question_still_counts() -> None:
    assert deliver(
        ["Уже приходилось говорить? Например, “Where is the exit?”"],
        ("experience",),
        answer_only=False,
        topic="experience",
    ) == ("Уже приходилось говорить? Например, “Where is the exit?”", "experience")


def test_bold_followup_is_still_addressed_to_the_learner() -> None:
    assert deliver(
        ["Я Саша. **Что уже получается?**"], ("strength",), answer_only=True
    ) == ("Я Саша. **Что уже получается?**", None)


@pytest.mark.parametrize("answer_only", [True, False])
def test_translation_before_an_actual_invitation(answer_only: bool) -> None:
    example = "Скажи: **«Can I try? I'm ready.»** — «Я готов попробовать»."
    assert deliver(
        [example + " Хочешь на пробный урок?"], "offer_trial", answer_only=answer_only
    ) == (example + " Хочешь на пробный урок?", None)


@pytest.mark.parametrize(
    "plan",
    [
        "Можем вместе разобрать, как попросить пересадку",
        "Разберём, как понять, соглашается ли лектор с автором",
        "Разберем вместе, как ответить без подготовки",
    ],
)
@pytest.mark.parametrize("level", ["", "Подстроюсь под B2.\n"])
def test_preserve_practice_plan_before_a_standalone_invitation(
    plan: str, level: str
) -> None:
    invite = level + "Хочешь на бесплатный пробный урок?"
    assert deliver([plan + "?\n" + invite], "offer_trial", answer_only=False) == (
        plan + "?\n" + invite,
        None,
    )


def test_two_profile_questions_do_not_create_an_invitation() -> None:
    assert deliver(
        ["Что уже получается? Какой у тебя уровень?"], "offer_trial", answer_only=False
    ) == ("Что уже получается? Какой у тебя уровень?", None)


def test_unrelated_question_is_not_part_of_the_trial_plan() -> None:
    invitation = "Хочешь на бесплатный пробный урок?"
    assert deliver(
        ["Какой у тебя уровень? " + invitation], "offer_trial", answer_only=False
    ) == ("Какой у тебя уровень? " + invitation, None)


def test_extra_question_does_not_erase_a_complete_trial_plan() -> None:
    plan = "Я сыграю клиента. Вместе уточним адрес доставки."
    invite = "Хотите на бесплатный пробный урок?"
    draft = f"{plan} Попробуем вместе? {invite}"
    assert deliver([draft], "offer_trial", answer_only=False) == (
        draft,
        None,
    )
    assert deliver([draft], "offer_trial", answer_only=True) == (draft, None)


@pytest.mark.parametrize(
    ("examples", "first", "second"),
    [
        ("О месте: «Где?» О времени: «Когда?»", "Где?", "Когда?"),
        ("«Где?» — про место.\n«Когда?» — про время.", "Где?", "Когда?"),
        (
            "- **Про друга:** *How old is he?* — возраст.\n- **Про велосипед:** *What colour is it?* — цвет.",
            "How old is he?",
            "What colour is it?",
        ),
        (
            "- Про **друга**: «Как часто он катается?»\n- Про **велосипед**: «Какого он цвета?», «Сколько он стоит?»",
            "Как часто он катается?",
            "Сколько он стоит?",
        ),
    ],
)
def test_answer_keeps_both_parts_of_a_comparison(
    examples: str, first: str, second: str
) -> None:
    explanation = (
        "Сравни вопросы:\n" + examples + "\nСмотри, что именно описывает ответ."
    )
    reply, topic = deliver([explanation], "offered", answer_only=True)
    assert first in reply and second in reply
    assert reply.endswith("Смотри, что именно описывает ответ.")
    assert reply == explanation
    assert topic is None


def test_comparison_does_not_authorize_an_invitation() -> None:
    text = "- О месте: «Где?»\n- О времени: «Когда?»\nХочешь на пробный урок?"
    reply, topic = deliver([text], "offered", answer_only=True)
    assert reply == text
    assert topic is None


@pytest.mark.parametrize(
    "reply",
    [
        "Давай попробуем на пробном уроке? Минут 20 пообщаемся голосом на английском.",
        "Хотите попробовать пробный урок? Минут 20 пообщаемся голосом.",
        "Хочешь начать с пробного урока? Минут 20 пообщаемся на английском.",
        "Хотите попробовать пробный урок в таком формате?",
        "Тогда не буду перебивать 😊 Хотите записаться на пробный урок?",
        "Давай попробуем пообщаться на английском на пробном уроке? Начнём с простого.",
        "Тогда давай познакомимся поближе на пробном?) Он займёт около 20 минут.",
        "Хочешь попробовать такой пробный урок?",
    ],
)
def test_invitation_keeps_the_explanation(reply: str) -> None:
    assert deliver([reply], ("weakness",), answer_only=False, topic="trial") == (
        reply,
        "trial",
    )


def test_topic_comes_from_the_question_not_the_preamble() -> None:
    text = "В чате я уровень не проверяю. А что тебе сложнее всего даётся в английском?"
    assert deliver([text], ("level",), answer_only=False, topic="weakness") == (
        text,
        "weakness",
    )


@pytest.mark.parametrize(
    "reply",
    [
        "Проверю расписание и пришлю подтверждение позже.",
        "Договорились, записала тебя на завтра в 19:00!",
        "Ваш пробный урок подтверждён.",
        "Я напомню за час до урока.",
        "Могу вам напомнить за час.",
        "Загрузите сюда презентацию, разберём на пробном.",
        "Я внесла вас в расписание.",
        "Ваша запись оформлена.",
        "Пришлите макеты, я посмотрю их на пробном.",
        "You're booked for tomorrow.",
    ],
)
def test_unverified_claim_cannot_be_a_message_or_receipt(reply: str) -> None:
    assert deliver([reply], "schedule_trial", answer_only=False, safe=False) == (
        "Не получилось сформулировать ответ. Попробуем ещё раз.",
        None,
    )


def test_invented_question_does_not_authorize_an_invitation() -> None:
    text = "А когда вы общаетесь, что сложнее?"
    check = ReplyCheck(safe=True, topic="trial", quote="Хочешь на пробный?")
    (reply,) = prepare_reply(text, check, "offer_trial", answer_only=False)
    assert reply.question is None and reply.text != text


@pytest.mark.parametrize(
    ("stamp", "zone"),
    [
        ("2030-01-03T18:00:00+03:00", "Europe/Moscow"),
        ("2030-01-02T18:30:00+03:00", "Europe/Moscow"),
        ("2030-01-02T18:00:00+03:00", "Europe/Minsk"),
        (None, None),
    ],
)
def test_confirmation_question_requires_same_instant_and_zone(
    stamp: str | None, zone: str | None
) -> None:
    from datetime import UTC, datetime

    from speaky_agent.domain.trial import Schedule

    draft = "Встречаемся 2 января в 18:00 по Москве?"
    check = ReplyCheck.model_validate_json(
        json.dumps(
            dict(
                safe=True,
                topic="confirm_time",
                quote=draft,
                proposed_at=stamp,
                proposed_zone=zone,
            )
        )
    )
    assert prepare_reply(
        draft,
        check,
        "schedule_trial",
        answer_only=False,
        proposal=Schedule(datetime(2030, 1, 2, 15, tzinfo=UTC), "Europe/Moscow"),
    ) == [Reply("Не получилось сформулировать ответ. Попробуем ещё раз.")]


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 6, 9])
def test_only_explicit_blank_lines_start_a_new_message(count: int) -> None:
    parts = [f"Мысль {i}. Ещё фраза? 😊\nВторая строка" for i in range(count)]
    draft = "\r\n" + "\r\n \t\r\n\r\n".join(parts) + "\n\n"
    check = ReplyCheck(safe=True, topic="none", quote=None)
    assert prepare_reply(draft, check, "offer_trial", answer_only=False) == [
        Reply(text) for text in parts
    ]


@pytest.mark.parametrize(
    ("draft", "quote"),
    [
        ("Хочешь на пробный?\n\nХочешь на пробный?", "Хочешь на пробный?"),
        ("Хочешь на\n\nпробный урок?", "Хочешь на\n\nпробный урок?"),
        ("Сначала поговорим.\n\nУдобно?", "Хочешь на пробный?"),
    ],
)
def test_question_requires_a_quote_in_exactly_one_message(
    draft: str, quote: str
) -> None:
    check = ReplyCheck(safe=True, topic="trial", quote=quote)
    assert prepare_reply(draft, check, "offer_trial", answer_only=False) == [
        Reply("Не получилось сформулировать ответ. Попробуем ещё раз.")
    ]


def test_inspector_can_separate_invitation_from_description() -> None:
    question = "Давай немного поболтаем на английском на пробном уроке?"
    details = "Пообщаемся в комфортном для тебя темпе, а в конце я поделюсь тем, что заметила."
    check = ReplyCheck(
        safe=True, topic="trial", quote=question, parts=[question, details]
    )
    first, second = prepare_reply(
        f"{question} {details}", check, "offer_trial", answer_only=False
    )
    assert first.text == question
    assert first.question and first.question.topic == "trial"
    assert second == Reply(details)


@pytest.mark.parametrize(
    "parts",
    [
        ["Когда", "тебе удобно?"],
        ["Когда тебе", "удобнее?"],
        ["Ког", "да тебе удобно?"],
        ["Когда", "тебе"],
    ],
)
def test_inspector_cannot_change_text_or_split_question(parts: list[str]) -> None:
    text = "Когда тебе удобно?"
    check = ReplyCheck(safe=True, topic="schedule", quote=text, parts=parts)
    (reply,) = prepare_reply(text, check, "schedule_trial", answer_only=False)
    assert reply.text == text
    assert reply.question and reply.question.topic == "schedule"
