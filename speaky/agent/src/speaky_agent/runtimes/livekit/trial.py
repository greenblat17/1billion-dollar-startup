import re
from collections.abc import Callable
from datetime import datetime
from typing import Literal

from livekit.agents import function_tool

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.profile import StudentContext
from speaky_agent.domain.trial import Schedule, resolve_schedule

CLARIFY_TIME = "Подскажи, пожалуйста, календарную дату, время в 24-часовом формате и часовой пояс для пробного урока?"


class TrialTool:
    def __init__(
        self,
        now: Callable[[], datetime],
        context: StudentContext,
        text: str,
        *,
        received_at: datetime,
    ) -> None:
        self.now = now
        self.text = text.casefold()
        self.student = [
            (item.text.casefold(), item.received_at)
            for item in context.history
            if isinstance(item, HistoryItem) and item.role == "user"
        ] + [(self.text, received_at)]
        self.choice: Schedule | str | None = None

    def _quoted(self, quote: str) -> bool:
        return bool(quote.strip()) and any(
            quote.casefold() in text for text, _ in self.student
        )

    def _period_matches(self, period: Literal["am", "pm"], quote: str) -> bool:
        # A quoted number or city proves nothing about the choice of half-day.
        fragment = quote.strip().casefold()
        if not fragment:
            return False
        marker = re.compile(
            r"(?<![a-zа-яё])(?:(?P<am>утр(?:о|а|ом)|ночи|ночью|morning|a\.?m\.?)"
            r"|(?P<pm>вечер(?:а|ом)?|дн[её]м|дня|afternoon|evening|p\.?m\.?))(?!\w)"
        )
        quoted = re.compile(rf"(?<![a-zа-яё]){re.escape(fragment)}(?!\w)")
        # Check the whole latest answer so a partial quote cannot select
        # one of two alternatives or revive a superseded choice.
        for text, _ in reversed(self.student):
            markers = list(marker.finditer(text))
            if not markers:
                continue
            if len(markers) != 1 or markers[0].lastgroup != period:
                return False
            token = markers[0]
            if re.search(r"\b(?:не|not|i)\s+$", text[: token.start()]):
                return False
            return any(
                match.start() <= token.start() and token.end() <= match.end()
                for match in quoted.finditer(text)
            )
        return False

    def _day_sources(self, quote: str) -> tuple[datetime | None, ...]:
        if not quote.strip():
            return ()
        pattern = re.compile(rf"(?<!\w){re.escape(quote.casefold())}(?!\w)")
        return tuple(stamp for text, stamp in self.student if pattern.search(text))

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
        # A redundant PM can be dropped only when the quoted clock itself
        # already encodes that exact afternoon time. Never shift 07:00 to 19:00.
        if (
            period == "pm"
            and period_quote == clock
            and re.fullmatch(r"(?:1[3-9]|2[0-3]):[0-5][0-9]", clock)
        ):
            period = None
        sources = self._day_sources(day_quote)
        relative = re.findall(
            r"\b(завтра|tomorrow|сегодня|today)\b", day_quote.casefold()
        )
        if self.choice is not None or len(relative) > 1:
            self.choice = CLARIFY_TIME
        elif not sources or not any(
            re.search(rf"(?<![\d:]){re.escape(clock)}(?![\d:])", text)
            for text, _ in self.student
        ):
            self.choice = CLARIFY_TIME
        elif period and not self._period_matches(period, period_quote or ""):
            self.choice = "Ты имеешь в виду утро или вечер?"
        elif not self._quoted(zone_quote):
            self.choice = "В каком часовом поясе или городе ты будешь?"
        elif not any(
            q and q.casefold() in self.text
            for q in (day_quote, clock, zone_quote, period_quote)
        ):
            self.choice = CLARIFY_TIME
        else:
            if relative:
                day = "tomorrow" if relative[0] in ("завтра", "tomorrow") else "today"
            self.choice = (
                resolve_schedule(
                    self.now(), day, clock, timezone, period, quoted_at=sources
                )
                or CLARIFY_TIME
            )
        return "Выбор времени передан на проверку."
