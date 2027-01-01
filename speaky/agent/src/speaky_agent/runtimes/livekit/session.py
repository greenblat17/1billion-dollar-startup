import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Protocol

from livekit.agents import (
    Agent,
    AgentSession,
    APIConnectOptions,
    APIError,
    FlushSentinel,
    ModelSettings,
    SessionConnectOptions,
    llm,
)
from livekit.agents.voice import SpeechHandle
from livekit.plugins.openai import LLM

from speaky_agent.domain.profile import StudentContext
from speaky_agent.domain.trial import Schedule
from speaky_agent.domain.turn import Batch, Reply, Start
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter, TurnClient
from speaky_agent.services.onboarding import Onboarding, TrialResult

from .onboarding import DialogueState
from .tools import OnboardingTools
from .trial import time_proposal


class TextSession(Protocol):
    async def start(self, *, agent: Agent, record: bool) -> None: ...
    def generate_reply(self, *, user_input: str) -> SpeechHandle: ...


class _TextAgent(Agent):
    client: TurnClient
    actions: OnboardingTools
    invalid_call = False

    @classmethod
    def create(
        cls, client: TurnClient, actions: OnboardingTools, *, writable: bool
    ) -> "_TextAgent":
        agent = cls(
            chat_ctx=restored_chat(actions.state.context),
            instructions=actions.state.instructions(tools=writable),
            tools=[
                actions.save_goal,
                actions.record_profile,
                actions.schedule_trial_lesson,
            ]
            if writable
            else [],
        )
        agent.client = client
        agent.actions = actions
        return agent

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> AsyncIterator[llm.ChatChunk | str | FlushSentinel]:
        # LiveKit snapshots the registered tools for the entire speech handle.
        # Limit the provider to the current stage on each SDK continuation.
        await self.actions.state.workflow.guard(self.actions.applied)
        tools = [tool for tool in tools if tool.id in self.actions.allowed]
        self.client.reset_stream()
        # LiveKit starts tools while streaming and repairs malformed JSON. Only
        # release a complete, single command to the SDK for execution.
        chunks = [
            chunk
            async for chunk in Agent.default.llm_node(
                self, chat_ctx, tools, model_settings
            )
        ]
        deltas = [
            chunk.delta
            for chunk in chunks
            if isinstance(chunk, llm.ChatChunk) and chunk.delta
        ]
        calls = [call for delta in deltas for call in delta.tool_calls]
        if (
            calls
            or self.client.has_tool_delta
            or self.client.finish_reason == "tool_calls"
        ):
            if (
                len(calls) != 1
                or self.client.finish_reason != "tool_calls"
                or calls[0].name not in {tool.id for tool in tools}
                or not calls[0].call_id.strip()
                or any(delta.content and delta.content.strip() for delta in deltas)
            ):
                self.invalid_call = True
                return
            try:
                if not isinstance(json.loads(calls[0].arguments), dict):
                    self.invalid_call = True
                    return
            except ValueError:
                self.invalid_call = True
                return
        for chunk in chunks:
            yield chunk


def restored_chat(context: StudentContext) -> llm.ChatContext:
    chat = llm.ChatContext()
    for item in context.history:
        chat.add_message(role=item.role, content=item.text)
    return chat


async def respond(session: TextSession, agent: _TextAgent) -> list[Reply]:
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
    # The final LLM continuation cannot invalidate an authoritative Core result.
    if error is not None and not (
        isinstance(error, APIError) and isinstance(actions.booking, TrialResult)
    ):
        raise error
    items = list(handle.chat_items)
    if any(item.type == "function_call_output" and item.is_error for item in items):
        raise RuntimeError("Onboarding tool execution failed")
    if isinstance(actions.booking, TrialResult):
        return [Reply(actions.booking.message)]
    if isinstance(actions.booking, Schedule):
        return [Reply(INVALID_BOOKING)]
    if agent.invalid_call or actions.failed:
        return [Reply(INVALID_WRITE)]
    if agent.client.finish_reason != "stop":
        raise RuntimeError("Model did not confirm a complete response")
    text = _text(items)
    if state.booking.proposal:
        return [time_proposal(state.booking.proposal)]
    return telegram_messages(text)


def _text(items: list[llm.ChatItem]) -> str:
    replies = [
        item.text_content
        for item in items
        if item.type == "message"
        and item.role == "assistant"
        and item.text_content
        and not item.interrupted
    ]
    (draft,) = replies
    if not draft.strip():
        raise RuntimeError("Missing onboarding reply")
    return draft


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
        state = DialogueState(onboarding, user, context, self.now)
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
                agent = _TextAgent.create(
                    client,
                    OnboardingTools(state, applied),
                    writable=isinstance(incoming, Batch),
                )
                session = AgentSession[None](
                    llm=model,
                    conn_options=SessionConnectOptions(llm_conn_options=options),
                )
                async with session:
                    return await respond(session, agent)


def telegram_messages(draft: str) -> list[Reply]:
    replies: list[Reply] = []
    lines: list[str] = []
    for line in draft.replace("\r\n", "\n").split("\n"):
        if line.strip():
            lines.append(line)
        elif lines:
            replies.append(Reply("\n".join(lines).strip()))
            lines.clear()
    if lines:
        replies.append(Reply("\n".join(lines).strip()))
    return replies
