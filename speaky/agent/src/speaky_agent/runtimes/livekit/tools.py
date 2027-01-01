import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Literal

from livekit.agents import RunContext, function_tool
from pydantic import AwareDatetime, ValidationError

from speaky_agent.domain.onboarding import Stage, WriteFailed
from speaky_agent.domain.trial import Schedule
from speaky_agent.services.onboarding import TrialResult

from .onboarding import DialogueState, Facts, Structured


class TrialArguments(Structured):
    starts_at: AwareDatetime
    timezone: str


def _facts_schema(name: Literal["save_goal", "record_profile"]) -> dict[str, object]:
    parameters = Facts.model_json_schema()
    properties = parameters["properties"]
    if name == "save_goal":
        description = "Сохрани новую или уточнённую цель и все сопутствующие факты этой реплики. Приведи точную цитату цели."
        parameters["required"] = ["category", "goal_quote"]
        for key in parameters["required"]:
            properties[key] = properties[key]["anyOf"][0]
    else:
        description = "Учти факты профиля, пропуски, решение о пробном и выбор времени без изменения цели. Не создаёт запись."
        del properties["category"], properties["goal_quote"]
    return dict(name=name, description=description, parameters=parameters)


def _result(success: bool, code: str, **data: object) -> str:
    return json.dumps(dict(success=success, code=code, data=data), ensure_ascii=False)


class OnboardingTools:
    def __init__(
        self,
        state: DialogueState,
        applied: Stage,
        verify: Callable[[Facts], Awaitable[Facts]],
    ) -> None:
        self.state = state
        self.applied = applied
        self.verify = verify
        self.facts: Facts | None = None
        self.agreed: Schedule | None = None
        self.booking: TrialResult | None = None
        self.active: asyncio.Task[object] | None = None

    @function_tool(raw_schema=_facts_schema("save_goal"))
    async def save_goal(
        self, context: RunContext[None], raw_arguments: dict[str, object]
    ) -> str:
        if not raw_arguments.get("category") or not raw_arguments.get("goal_quote"):
            return _result(False, "INVALID_GOAL")
        return await self._record(context)

    @function_tool(raw_schema=_facts_schema("record_profile"))
    async def record_profile(
        self, context: RunContext[None], raw_arguments: dict[str, object]
    ) -> str:
        if "category" in raw_arguments or "goal_quote" in raw_arguments:
            return _result(False, "INVALID_PROFILE")
        return await self._record(context)

    async def _record(self, context: RunContext[None]) -> str:
        if (
            self.active
            or self.facts is not None
            or self.agreed is not None
            or context.function_call.name
            not in {tool.id for tool in context.session.current_agent.tools}
        ):
            return _result(False, "STALE_CALL")
        call = context.function_call
        self.active = asyncio.current_task()
        try:
            try:
                facts = Facts.model_validate_json(call.arguments)
            except ValidationError:
                return _result(False, "INVALID_ARGUMENTS")
            try:
                facts = await self.verify(facts)
            except WriteFailed:
                return _result(False, "INVALID_EVIDENCE")
            await self.state.workflow.guard(self.applied)
            try:
                result = await self.state.apply(facts, call.call_id)
            except WriteFailed:
                return _result(False, "UNKNOWN")
            self.applied = result.stage
            self.facts = facts
            return _result(
                result.saved and result.goal == facts.category,
                "NO_CHANGE"
                if not result.saved
                else "PARTIAL"
                if result.goal != facts.category
                else "SAVED",
                goal=result.goal,
                profile_fields=list(result.profile.changes),
                questions=result.profile.outcomes,
                trial=self.state.trial,
            )
        finally:
            self.active = None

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
        agreed = self.agreed
        if (
            self.active
            or not agreed
            or self.state.step != "schedule_trial"
            or self.booking
            or context.function_call.name
            not in {tool.id for tool in context.session.current_agent.tools}
        ):
            return _result(False, "STALE_CALL")
        try:
            args = TrialArguments.model_validate_json(context.function_call.arguments)
        except ValidationError:
            return _result(False, "INVALID_ARGUMENTS")
        if (
            args.starts_at != agreed.starts_at
            or args.timezone != agreed.timezone
            or agreed.starts_at <= self.state.booking.now()
        ):
            return _result(False, "INVALID_TIME")
        self.active = asyncio.current_task()
        try:
            await self.state.workflow.guard(Stage.GOAL_KNOWN)
            self.booking = await self.state.workflow.schedule_trial(agreed)
            return _result(
                self.booking.code == "CONFIRMED",
                self.booking.code,
                message=self.booking.message,
            )
        finally:
            self.active = None
