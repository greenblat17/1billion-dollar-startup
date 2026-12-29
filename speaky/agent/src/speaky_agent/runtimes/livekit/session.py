import asyncio
from collections.abc import Callable
from typing import Literal, Protocol

from livekit.agents import (
    Agent,
    AgentSession,
    APIConnectOptions,
    FunctionToolsExecutedEvent,
    SessionConnectOptions,
    llm,
)
from livekit.plugins.openai import LLM

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.profile import StudentContext
from speaky_agent.domain.turn import Batch, Start
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.services.onboarding import Onboarding

from .onboarding import (
    CONFIRMED,
    RECORDED,
    UNCONFIRMED,
    UNRECORDED,
    GoalTool,
    Outcome,
    instructions,
)


class TextSession(Protocol):
    async def start(self, *, agent: Agent, record: bool) -> None: ...
    def on(
        self,
        event: Literal["function_tools_executed"],
        callback: Callable[[FunctionToolsExecutedEvent], None],
    ) -> object: ...


async def start(session: TextSession, agent: Agent) -> None:
    session.on("function_tools_executed", lambda event: event.cancel_tool_reply())
    await session.start(agent=agent, record=False)


def restored_chat(context: StudentContext) -> llm.ChatContext:
    chat = llm.ChatContext()
    for item in context.history:
        if isinstance(item, HistoryItem):
            chat.add_message(role=item.role, content=item.text)
            continue
        key = str(item.operation_id)
        if item.name == "save_goal":
            result = CONFIRMED if item.confirmed else UNCONFIRMED
        else:
            result = RECORDED if item.confirmed else UNRECORDED
        chat.items.extend(
            [
                llm.FunctionCall(
                    id=f"tool-call-{key}",
                    name=item.name,
                    call_id=item.call_id,
                    arguments=item.arguments,
                    extra={"operation_id": key},
                ),
                llm.FunctionCallOutput(
                    id=f"tool-result-{key}",
                    name=item.name,
                    call_id=item.call_id,
                    output=result,
                    is_error=False,
                ),
            ]
        )
    return chat


PAUSE_REPLIES = {
    "declined": "Хорошо, отложим. Можешь вернуться к этому, когда будет удобно.",
    "stopped": "Хорошо, остановимся здесь.",
}


class LiveKit:
    def __init__(self, provider: OpenRouter) -> None:
        self.provider = provider

    async def generate(
        self, context: StudentContext, incoming: Start | Batch, onboarding: Onboarding
    ) -> list[str]:
        user = (
            "/start"
            if isinstance(incoming, Start)
            else "\n".join(m.text for m in incoming.messages)
        )
        applied = await onboarding.restore(context.profile.goal)
        tool = GoalTool(onboarding, user, context)
        can_save = isinstance(incoming, Batch)
        if not can_save and tool.trial in PAUSE_REPLIES:
            await onboarding.guard(applied)
            return [PAUSE_REPLIES[tool.trial]]
        agent = Agent(
            instructions=instructions(tool, can_save=can_save),
            tools=[tool.save_goal, tool.record_profile] if can_save else [],
        )
        # The Agent constructor discards calls to tools no longer enabled.
        await agent.update_chat_ctx(
            restored_chat(context), exclude_invalid_function_calls=False
        )
        options = SessionConnectOptions(
            llm_conn_options=APIConnectOptions(
                max_retry=self.provider.retries, timeout=self.provider.timeout
            )
        )
        async with self.provider.client() as client:
            model = LLM.with_openrouter(
                model=self.provider.model,
                client=client,
                parallel_tool_calls=False,
                api_key=self.provider.key.get_secret_value(),
            )
            session = AgentSession[None](llm=model, conn_options=options)
            async with model, session:
                await start(session, agent)
                await onboarding.guard(applied)
                handle = session.generate_reply(user_input=user)
                try:
                    await handle
                except asyncio.CancelledError:
                    onboarding.cancel_tool()
                    raise
                if error := handle.exception():
                    raise error
                if tool.outcome != Outcome.UNUSED:
                    if tool.outcome == Outcome.FAILED:
                        return [
                            "Не удалось подтвердить сохранение данных. Давай попробуем ещё раз."
                        ]
                    if client.finish_reason != "tool_calls":
                        raise RuntimeError("Incomplete tool call")
                    profile = await onboarding.current_profile(
                        require_goal=tool.require_goal
                    )
                    applied = await tool.apply(agent, profile)
                    await onboarding.guard(applied)
                    if tool.trial != context.trial and tool.trial in PAUSE_REPLIES:
                        return [PAUSE_REPLIES[tool.trial]]
                    client.finish_reason = None
                    handle = session.generate_reply()
                    await handle
                    if error := handle.exception():
                        raise error
                if client.finish_reason != "stop":
                    raise RuntimeError("Model did not confirm a complete response")
                step = tool.step
                if isinstance(step, tuple):
                    await onboarding.asked(step)
                elif step == "offer_trial":
                    await onboarding.asked(("trial",))
                replies = [
                    item.text_content
                    for item in handle.chat_items
                    if item.type == "message"
                    and item.role == "assistant"
                    and item.text_content
                    and not item.interrupted
                ]
                if step == "schedule_trial":
                    first, _, rest = " ".join(replies).partition("?")
                    if "?" in rest:
                        return [first + "?"]
                return replies
