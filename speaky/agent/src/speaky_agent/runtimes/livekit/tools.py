import asyncio
from typing import Literal

from livekit.agents import RunContext, function_tool
from pydantic import ValidationError

from speaky_agent.domain.history import ToolCall
from speaky_agent.domain.onboarding import WriteFailed
from speaky_agent.domain.trial import Schedule, TimeIssue
from speaky_agent.prompts.onboarding import BOOK_TRIAL, TRIAL_REPLY
from speaky_agent.services.tools.onboarding import DialogueState

from .dto.onboarding import Facts
from .dto.trial import TrialArguments


def _facts_schema(name: Literal["save_goal", "record_profile"]) -> dict[str, object]:
    parameters = Facts.model_json_schema()
    properties = parameters["properties"]
    if name == "save_goal":
        description = (
            "Сохрани новую или уточнённую цель и сопутствующие факты этой реплики."
        )
        parameters["required"] = ["category"]
        properties["category"] = properties["category"]["anyOf"][0]
    else:
        description = "Учти факты профиля, решение о пробном и выбор времени без изменения цели. Не создаёт запись."
        del properties["category"]
    return dict(name=name, description=description, parameters=parameters)


class OnboardingTools:
    def __init__(self, state: DialogueState) -> None:
        self.state = state
        self.active: asyncio.Task[object] | None = None

    @function_tool(raw_schema=_facts_schema("save_goal"))
    async def save_goal(
        self, context: RunContext[None], raw_arguments: dict[str, object]
    ) -> str:
        if not raw_arguments.get("category"):
            return self.state.reject("INVALID_GOAL")
        return await self._record(context)

    @function_tool(raw_schema=_facts_schema("record_profile"))
    async def record_profile(
        self, context: RunContext[None], raw_arguments: dict[str, object]
    ) -> str:
        if "category" in raw_arguments:
            return self.state.reject("INVALID_PROFILE")
        return await self._record(context)

    async def _record(self, context: RunContext[None]) -> str:
        if self.active or context.function_call.name not in self.state.allowed:
            return self.state.reject("STALE_CALL")
        call = context.function_call
        self.active = asyncio.current_task()
        try:
            try:
                facts = Facts.model_validate_json(call.arguments).to_input()
            except ValidationError:
                return self.state.reject("INVALID_ARGUMENTS")
            if not self.state.valid_removals(facts):
                return self.state.reject("INVALID_ARGUMENTS")
            await self.state.workflow.guard(self.state.applied)
            try:
                result = await self.state.apply(
                    facts, ToolCall(call.name, call.call_id, call.arguments)
                )
            except WriteFailed:
                if self.state.outcomes != self.state.context.question_outcomes:
                    await context.session.current_agent.update_instructions(
                        self.state.instructions()
                    )
                return self.state.reject("UNKNOWN")
            choice = self.state.advance(result.stage, facts)
            await self._apply_stage(context, choice)
            return result.output
        finally:
            self.active = None

    async def _apply_stage(
        self, context: RunContext[None], choice: Schedule | TimeIssue | None
    ) -> None:
        if isinstance(choice, Schedule):
            args = TrialArguments(starts_at=choice.starts_at, timezone=choice.timezone)
            instructions = f"{BOOK_TRIAL}\n{args.model_dump_json()}"
        else:
            instructions = self.state.instructions(choice)
        await context.session.current_agent.update_instructions(instructions)
        if context.session.current_agent.instructions != instructions:
            raise RuntimeError("Incomplete onboarding configuration")

    @function_tool(
        raw_schema={
            "name": "schedule_trial_lesson",
            "description": "Запиши на пробный урок только на согласованное время. Передай дату с UTC-смещением и часовой пояс IANA без изменений.",
            "parameters": TrialArguments.model_json_schema(),
        }
    )
    async def schedule_trial_lesson(
        self, context: RunContext[None], raw_arguments: dict[str, object]
    ) -> str:
        output = await self._schedule(context)
        await context.session.current_agent.update_instructions(TRIAL_REPLY)
        return output

    async def _schedule(self, context: RunContext[None]) -> str:
        agreed = self.state.booking
        if (
            self.active
            or not isinstance(agreed, Schedule)
            or self.state.step != "schedule_trial"
            or context.function_call.name not in self.state.allowed
        ):
            return self.state.reject("STALE_CALL")
        try:
            args = TrialArguments.model_validate_json(context.function_call.arguments)
        except ValidationError:
            return self.state.reject("INVALID_ARGUMENTS")
        self.active = asyncio.current_task()
        try:
            call = context.function_call
            return await self.state.book(
                agreed,
                args.starts_at,
                args.timezone,
                ToolCall(call.name, call.call_id, call.arguments),
            )
        finally:
            self.active = None
