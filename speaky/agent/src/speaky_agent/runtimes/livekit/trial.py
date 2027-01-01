from collections.abc import Callable
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from speaky_agent.domain.profile import StudentContext, source_quote
from speaky_agent.domain.trial import Schedule, resolve_schedule


class TimeIssue(StrEnum):
    INVALID = "Дата, время или часовой пояс не подтверждены"
    PERIOD = "Неизвестно, утро или вечер"
    ZONE = "Неизвестен часовой пояс"
    NOW = "Сейчас начать звонок нельзя. Попроси выбрать будущее время и указать часовой пояс. Нет данных о занятости или свободных слотах"


class TimeChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    clock: str
    clock_quote: str
    period: Literal["am", "pm", "24h", "ambiguous"]
    period_quote: str | None = None
    day: str | None = None
    day_quote: str | None = None
    timezone: str | None = None
    zone_quote: str | None = None


class TrialTime:
    def __init__(
        self,
        now: Callable[[], datetime],
        context: StudentContext,
        text: str,
        *,
        received_at: datetime,
    ) -> None:
        self.now = now
        self.text = text
        self.received_at = received_at
        self.student = [
            (item.text, item.received_at)
            for item in context.history
            if item.role == "user"
        ] + [(text, received_at)]
        self.proposal: Schedule | None = None
        self.previous = (
            context.last_question.proposal if context.last_question else None
        )

    def sources(self, quote: str | None) -> tuple[datetime | None, ...]:
        if not quote:
            return ()
        return tuple(stamp for text, stamp in self.student if source_quote(text, quote))

    def confirm(self, quote: str) -> Schedule | TimeIssue:
        if (
            self.previous
            and source_quote(self.text, quote)
            and self.previous.starts_at > self.now()
        ):
            return self.previous
        return TimeIssue.INVALID

    def resolve(self, choice: TimeChoice) -> Schedule | TimeIssue:
        if not self.sources(choice.clock_quote):
            return TimeIssue.INVALID
        if choice.period == "ambiguous":
            return TimeIssue.PERIOD
        period = choice.period if choice.period in ("am", "pm") else None
        if period and (
            not self.sources(choice.period_quote)
            or choice.period_quote
            in (choice.clock_quote, choice.zone_quote, choice.day_quote)
        ):
            return TimeIssue.PERIOD
        if not choice.timezone or not self.sources(choice.zone_quote):
            return TimeIssue.ZONE
        if not any(
            q and source_quote(self.text, q)
            for q in (
                choice.day_quote,
                choice.clock_quote,
                choice.zone_quote,
                choice.period_quote if period else None,
            )
        ):
            return TimeIssue.INVALID
        now = self.now()
        if choice.day is None and choice.day_quote is None:
            for day in ("today", "tomorrow"):
                self.proposal = resolve_schedule(
                    now,
                    day,
                    choice.clock,
                    choice.timezone,
                    period,
                    quoted_at=(self.received_at,),
                )
                if self.proposal:
                    break
            return TimeIssue.INVALID
        sources = self.sources(choice.day_quote)
        if not sources or not choice.day:
            return TimeIssue.INVALID
        return (
            resolve_schedule(
                now,
                choice.day,
                choice.clock,
                choice.timezone,
                period,
                quoted_at=sources,
            )
            or TimeIssue.INVALID
        )
