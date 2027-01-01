import asyncio
import json
from typing import Literal

from livekit.agents import RunContext, function_tool
from pydantic import AwareDatetime, ValidationError

from speaky_agent.domain.onboarding import Stage, WriteFailed
from speaky_agent.domain.trial import Schedule
from speaky_agent.prompts.onboarding import BOOK_TRIAL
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


def _result(code: str, **data: object) -> str:
    success = code in ("SAVED", "CONFIRMED")
    return json.dumps(dict(success=success, code=code, data=data), ensure_ascii=False)


class OnboardingTools:
    def __init__(
        self,
        state: DialogueState,
        applied: Stage,
    ) -> None:
        self.state = state
        self.applied = applied
        self.recorded = False
        self.failed = False
        self.retry_skills: list[tuple[str, str]] | None = None
        self.booking: Schedule | TrialResult | None = None
        self.active: asyncio.Task[object] | None = None

    @property
    def allowed(self) -> set[str]:
        if self.failed:
            return set()
        if isinstance(self.booking, Schedule):
            return {"schedule_trial_lesson"}
        if self.recorded:
            return set()
        if self.retry_skills is not None:
            return {"record_profile"}
        return {"save_goal", "record_profile"}

    def _reject(self, code: str) -> str:
        self.failed = True
        return _result(code)

    @function_tool(raw_schema=_facts_schema("save_goal"))
    async def save_goal(
        self, context: RunContext[None], raw_arguments: dict[str, object]
    ) -> str:
        if not raw_arguments.get("category") or not raw_arguments.get("goal_quote"):
            return self._reject("INVALID_GOAL")
        return await self._record(context)

    @function_tool(raw_schema=_facts_schema("record_profile"))
    async def record_profile(
        self, context: RunContext[None], raw_arguments: dict[str, object]
    ) -> str:
        if "category" in raw_arguments or "goal_quote" in raw_arguments:
            return self._reject("INVALID_PROFILE")
        return await self._record(context)

    async def _record(self, context: RunContext[None]) -> str:
        if self.active or context.function_call.name not in self.allowed:
            return self._reject("STALE_CALL")
        call = context.function_call
        self.active = asyncio.current_task()
        try:
            try:
                facts = Facts.model_validate_json(call.arguments)
            except ValidationError:
                return self._reject("INVALID_ARGUMENTS")
            if self.retry_skills is not None and (
                not facts.only_skills() or facts.skill_labels != self.retry_skills
            ):
                return self._reject("INVALID_EVIDENCE")
            if self.state.needs_quotes(facts):
                if self.retry_skills is not None:
                    return self._reject("INVALID_EVIDENCE")
                self.retry_skills = facts.skill_labels
                return _result(
                    "INVALID_EVIDENCE",
                    message="Повтори только те же навыки с дословными цитатами.",
                )
            await self.state.workflow.guard(self.applied)
            try:
                result = await self.state.apply(facts, call.call_id)
            except WriteFailed:
                return self._reject("UNKNOWN")
            self.applied = result.stage
            self.recorded = True
            await self._apply_stage(context, facts)
            if not result.saved:
                code = "NO_CHANGE"
            elif result.goal != facts.category:
                code = "PARTIAL"
            else:
                code = "SAVED"
            return _result(
                code,
                goal=result.goal,
                profile_fields=list(result.profile.changes),
                questions=result.profile.outcomes,
                trial=self.state.trial,
            )
        finally:
            self.active = None

    async def _apply_stage(self, context: RunContext[None], facts: Facts) -> None:
        choice = self.state.schedule(facts)
        if isinstance(choice, Schedule):
            self.booking = choice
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
        agreed = self.booking
        if (
            self.active
            or not isinstance(agreed, Schedule)
            or self.state.step != "schedule_trial"
            or context.function_call.name not in self.allowed
        ):
            return self._reject("STALE_CALL")
        try:
            args = TrialArguments.model_validate_json(context.function_call.arguments)
        except ValidationError:
            return self._reject("INVALID_ARGUMENTS")
        if (
            args.starts_at != agreed.starts_at
            or args.timezone != agreed.timezone
            or agreed.starts_at <= self.state.booking.now()
        ):
            return self._reject("INVALID_TIME")
        self.active = asyncio.current_task()
        try:
            await self.state.workflow.guard(Stage.GOAL_KNOWN)
            self.booking = await self.state.workflow.schedule_trial(agreed)
            return _result(self.booking.code, message=self.booking.message)
        finally:
            self.active = None
