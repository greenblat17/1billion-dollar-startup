import re
from datetime import datetime
from typing import Literal

from livekit.agents import function_tool

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.profile import StudentContext
from speaky_agent.domain.trial import Schedule, resolve_schedule

CLARIFY_TIME = "Подскажи, пожалуйста, дату, время в 24-часовом формате и часовой пояс для пробного урока?"


class TrialTool:
    def __init__(self, now: datetime, context: StudentContext, text: str) -> None:
        self.now = now
        self.text = text.casefold()
        self.student = [
            item.text.casefold()
            for item in context.history
            if isinstance(item, HistoryItem) and item.role == "user"
        ] + [self.text]
        self.choice: Schedule | str | None = None

    def _quoted(self, quote: str) -> bool:
        return bool(quote.strip()) and any(
            quote.casefold() in text for text in self.student
        )

    @function_tool
    async def schedule_trial_lesson(
        self,
        day: str,
        day_quote: str,
        clock: str,
        timezone: str,
        zone_quote: str,
        period: Literal["am", "pm"] | None = None,
        period_quote: str | None = None,
    ) -> str:
        """Request the agreed trial. Only after a student specifies a definite time and zone.

        Args:
            day: today or tomorrow for relative dates, otherwise YYYY-MM-DD.
            day_quote: Exact student quote for the date, e.g. завтра.
            clock: Verbatim numeric clock from the student, e.g. 7 or 19:30. Do not convert 7 to 19.
            timezone: IANA name for the student's explicit city or zone.
            zone_quote: Exact student quote identifying their city or timezone.
            period: am or pm only for an explicit morning/evening with 12-hour time.
            period_quote: Exact student words for am or pm, e.g. вечером.
        """
        if (
            period is None
            and re.fullmatch(r"[0-9]{2}", clock)
            and re.search(rf"(?<![\d:]){clock}:00(?![\d:])", self.text)
        ):
            clock += ":00"
        if self.choice is not None:
            self.choice = CLARIFY_TIME
        elif not self._quoted(day_quote) or not any(
            re.search(rf"(?<![\d:]){re.escape(clock)}(?![\d:])", text)
            for text in self.student
        ):
            self.choice = CLARIFY_TIME
        elif period and not self._quoted(period_quote or ""):
            self.choice = "Ты имеешь в виду утро или вечер?"
        elif not self._quoted(zone_quote):
            self.choice = "В каком часовом поясе или городе ты будешь?"
        elif not any(
            q and q.casefold() in self.text
            for q in (day_quote, clock, zone_quote, period_quote)
        ):
            self.choice = CLARIFY_TIME
        else:
            if day_quote.casefold() in ("завтра", "tomorrow"):
                day = "tomorrow"
            elif day_quote.casefold() in ("сегодня", "today"):
                day = "today"
            self.choice = (
                resolve_schedule(self.now, day, clock, timezone, period) or CLARIFY_TIME
            )
        return "Выбор времени передан на проверку."
