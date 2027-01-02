import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from livekit.agents import (
    Agent,
    AgentSession,
    APIConnectOptions,
    APIError,
    SessionConnectOptions,
    llm,
)
from livekit.agents.voice import SpeechHandle
from livekit.plugins.openai import LLM

from speaky_agent.domain.profile import StudentContext
from speaky_agent.domain.trial import Schedule
from speaky_agent.domain.turn import Batch, Reply, Start
from speaky_agent.dto.trial import TrialResult
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.presentation.telegram import telegram_messages
from speaky_agent.presentation.trial import time_proposal
from speaky_agent.services.onboarding import Onboarding
from speaky_agent.services.tools.onboarding import DialogueState

from .agent import TextAgent
from .tools import OnboardingTools


class TextSession(Protocol):
    async def start(self, *, agent: Agent, record: bool) -> None: ...
    def generate_reply(self, *, user_input: str) -> SpeechHandle: ...


async def respond(session: TextSession, agent: TextAgent) -> list[Reply]:
    actions = agent.actions
    state = actions.state
    await session.start(agent=agent, record=False)
    handle = session.generate_reply(user_input=state.text)
    try:
        await handle
    except asyncio.CancelledError:
        if actions.active:
            actions.active.cancel()
        raise
    error = handle.exception()
    if error is not None and not (
        isinstance(error, APIError) and isinstance(state.booking, TrialResult)
    ):
        raise error
    items = list(handle.chat_items)
    if any(item.type == "function_call_output" and item.is_error for item in items):
        raise RuntimeError("Onboarding tool execution failed")
    if isinstance(state.booking, TrialResult):
        when = state.booking.confirmed_time
        if (
            when
            and error is None
            and not agent.invalid_call
            and agent.client.finish_reason == "stop"
        ):
            draft = _text(items)
            if draft and when in draft:
                return [Reply(draft.strip())]
        return [Reply(state.booking.message)]
    if isinstance(state.booking, Schedule):
        return [Reply(INVALID_BOOKING)]
    if agent.invalid_call or state.failed:
        return [Reply(INVALID_WRITE)]
    if agent.client.finish_reason != "stop":
        raise RuntimeError("Model did not confirm a complete response")
    text = _text(items)
    if not text:
        raise RuntimeError("Missing onboarding reply")
    if state.time.proposal:
        return [time_proposal(state.time.proposal)]
    return telegram_messages(text)


def _text(items: list[llm.ChatItem]) -> str | None:
    replies = [
        item.text_content
        for item in items
        if item.type == "message"
        and item.role == "assistant"
        and item.text_content
        and not item.interrupted
    ]
    return replies[0] if len(replies) == 1 and replies[0].strip() else None


INVALID_WRITE = "Не удалось подтвердить сохранение данных. Попробуем ещё раз."
INVALID_BOOKING = (
    "Не удалось подтвердить запись. Уточни, пожалуйста, дату, время и часовой пояс."
)


class LiveKit:
    def __init__(
        self,
        provider: OpenRouter,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.now = now
        self.provider = provider

    async def generate(
        self, context: StudentContext, incoming: Start | Batch, onboarding: Onboarding
    ) -> list[Reply]:
        user = (
            "/start"
            if isinstance(incoming, Start)
            else "\n".join(m.text for m in incoming.messages)
        )
        applied = await onboarding.restore(context.profile.goal)
        state = DialogueState(onboarding, user, context, self.now, applied)
        options = APIConnectOptions(
            max_retry=self.provider.retries, timeout=self.provider.timeout
        )
        async with self.provider.client() as client:
            model = LLM.with_openrouter(
                model=self.provider.model,
                client=client,
                parallel_tool_calls=False,
                api_key=self.provider.key.get_secret_value(),
            )
            async with model:
                agent = await TextAgent.create(
                    client,
                    OnboardingTools(state),
                    writable=isinstance(incoming, Batch),
                )
                session = AgentSession[None](
                    llm=model,
                    conn_options=SessionConnectOptions(llm_conn_options=options),
                )
                async with session:
                    return await respond(session, agent)
