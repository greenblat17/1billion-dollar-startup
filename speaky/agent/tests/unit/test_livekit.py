import asyncio
from unittest.mock import AsyncMock

import httpx2
import pytest
from livekit.agents import APIConnectionError
from pydantic import SecretStr

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.ids import MessageID, UpdateID
from speaky_agent.domain.onboarding import Stage
from speaky_agent.domain.profile import Profile, StudentContext
from speaky_agent.domain.turn import Batch, Message
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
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
    assert outputs == ["new reply"]
    assert transport.closed
    assert len(transport.requests) == 1
    assert all(
        value in transport.requests[0]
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
    assert prepare_reply([reply], ("strength",), answer_only=answer_only) == (
        reply,
        None,
    )


def test_phrasing_example_cannot_be_a_trial_offer() -> None:
    example = "Например, «Would you like a free trial lesson?»"
    assert prepare_reply(
        [example + " Что уже получается?"], "offer_trial", answer_only=False
    ) == (example, None)
    actual = "Слово «order» знакомо?"
    assert prepare_reply([actual], ("strength",), answer_only=False) == (
        actual,
        "strength",
    )


def test_scheduling_without_a_question_requests_time_in_plain_language() -> None:
    assert prepare_reply(
        ["Когда тебе удобно: укажи дату, точное время и часовой пояс."],
        "schedule_trial",
        answer_only=False,
    ) == ("Когда удобно встретиться и в каком часовом поясе?", None)


def test_scheduling_preserves_a_targeted_clarification() -> None:
    clarification = "В семь утра или вечера?"
    assert prepare_reply([clarification], "schedule_trial", answer_only=False) == (
        clarification,
        None,
    )


@pytest.mark.parametrize(
    ("raw", "delivered"),
    [
        (
            "Можно сказать:\n\n**“Could we try another day? Monday is busy.”**",
            "Можно сказать:\n\n“Could we try another day? Monday is busy.”",
        ),
        (
            'Например, "Could we meet earlier? I have a train." — «Можно пораньше, у меня поезд».',
            'Например, "Could we meet earlier? I have a train." — «Можно пораньше, у меня поезд».',
        ),
        (
            "Скажи: **«Can you show me? I'm lost.»** А что уже получается?",
            "Скажи: «Can you show me? I'm lost.»",
        ),
        (
            "Например, «How about a free trial? It's optional.» Хочешь на пробный?",
            "Например, «How about a free trial? It's optional.»",
        ),
        (
            "Скажи **“Can I try?”** — «Можно попробовать?»",
            "Скажи “Can I try?”",
        ),
        (
            "Можно так: **Could we try another day?**",
            "Можно так: «Could we try another day?»",
        ),
        (
            "Скажи: «Can you help?» — «Простите. Поможете?»",
            "Скажи: «Can you help?»",
        ),
        (
            "Например:\n- **Can we meet later?** — «Можем попозже?»\n- **Let's wait.**",
            "Например:\n- «Can we meet later?»",
        ),
        (
            "Лучше «When? Where?»",
            "Лучше «When?»",
        ),
    ],
)
def test_complete_example_is_not_a_question_to_the_learner(
    raw: str, delivered: str
) -> None:
    assert prepare_reply([raw], "offer_trial", answer_only=True) == (delivered, None)


def test_an_actual_question_before_a_quoted_question_still_counts() -> None:
    assert prepare_reply(
        ["Где пригодится английский? Например, “Where is the exit?”"],
        ("experience",),
        answer_only=False,
    ) == ("Где пригодится английский?", "experience")


def test_bold_followup_is_still_addressed_to_the_learner() -> None:
    assert prepare_reply(
        ["Я Саша. **Что уже получается?**"], ("strength",), answer_only=True
    ) == ("Я Саша.", None)


@pytest.mark.parametrize("answer_only", [True, False])
def test_translation_before_an_actual_invitation(answer_only: bool) -> None:
    example = "Скажи: **«Can I try? I'm ready.»** — «Я готов попробовать»."
    assert prepare_reply(
        [example + " Хочешь на пробный урок?"], "offer_trial", answer_only=answer_only
    ) == (example.replace("**", ""), None)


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
    assert prepare_reply([plan + "?\n" + invite], "offer_trial", answer_only=False) == (
        plan + ".\n" + invite,
        "trial",
    )


def test_two_profile_questions_do_not_create_an_invitation() -> None:
    assert prepare_reply(
        ["Что уже получается? Какой у тебя уровень?"], "offer_trial", answer_only=False
    ) == ("Что уже получается?", None)


def test_unrelated_question_is_not_part_of_the_trial_plan() -> None:
    invitation = "Хочешь на бесплатный пробный урок?"
    assert prepare_reply(
        ["Какой у тебя уровень? " + invitation], "offer_trial", answer_only=False
    ) == (invitation, "trial")


def test_extra_question_does_not_erase_a_complete_trial_plan() -> None:
    plan = "Я сыграю клиента. Вместе уточним адрес доставки."
    invite = "Хотите на бесплатный пробный урок?"
    draft = f"{plan} Попробуем вместе? {invite}"
    assert prepare_reply([draft], "offer_trial", answer_only=False) == (
        f"{plan}\n{invite}",
        "trial",
    )
    assert prepare_reply([draft], "offer_trial", answer_only=True) == (plan, None)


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
    reply, topic = prepare_reply([explanation], "offered", answer_only=True)
    assert first in reply and second in reply
    assert reply.endswith("Смотри, что именно описывает ответ.")
    assert "*" not in reply
    assert topic is None


def test_comparison_does_not_authorize_an_invitation() -> None:
    text = "- О месте: «Где?»\n- О времени: «Когда?»\nХочешь на пробный урок?"
    reply, topic = prepare_reply([text], "offered", answer_only=True)
    assert "пробный" not in reply
    assert topic is None
