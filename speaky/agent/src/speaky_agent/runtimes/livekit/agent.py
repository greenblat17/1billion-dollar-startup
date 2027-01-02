import json
from collections.abc import AsyncIterator

from livekit.agents import Agent, FlushSentinel, ModelSettings, llm

from speaky_agent.infrastructure.clients.openrouter.client import TurnClient

from .history import ProviderHistory, restored_chat
from .tools import OnboardingTools


class TextAgent(Agent):
    client: TurnClient
    actions: OnboardingTools
    invalid_call = False

    @classmethod
    async def create(
        cls, client: TurnClient, actions: OnboardingTools, *, writable: bool
    ) -> "TextAgent":
        agent = cls(
            instructions=actions.state.instructions(tools=writable),
            tools=[
                actions.save_goal,
                actions.record_profile,
                actions.schedule_trial_lesson,
            ]
            if writable
            else [],
        )
        await agent.update_chat_ctx(
            restored_chat(actions.state.context), exclude_invalid_function_calls=False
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
        state = self.actions.state
        await state.workflow.guard(state.applied)
        tools = [tool for tool in tools if tool.id in state.allowed]
        self.client.reset_stream()
        chunks = [
            chunk
            async for chunk in Agent.default.llm_node(
                self, ProviderHistory(chat_ctx.items), tools, model_settings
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
