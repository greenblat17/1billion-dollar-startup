from collections.abc import Callable
from datetime import datetime

from speaky_agent.domain.profile import StudentContext
from speaky_agent.domain.trial import Schedule, TimeIssue, resolve_schedule
from speaky_agent.dto.trial import TimeSelection


class TrialTime:
    def __init__(
        self,
        now: Callable[[], datetime],
        context: StudentContext,
        *,
        received_at: datetime,
    ) -> None:
        self.now = now
        self.dates = [
            received_at,
            *(
                item.received_at
                for item in reversed(context.history)
                if item.role == "user"
            ),
        ]
        self.proposal: Schedule | None = None
        self.previous = context.last_reply.proposal if context.last_reply else None

    def confirm(self) -> Schedule | TimeIssue:
        if self.previous and self.previous.starts_at > self.now():
            return self.previous
        return TimeIssue.INVALID

    def resolve(self, choice: TimeSelection) -> Schedule | TimeIssue:
        if choice.period == "ambiguous":
            return TimeIssue.PERIOD
        if not choice.timezone:
            return TimeIssue.ZONE
        period = choice.period if choice.period in ("am", "pm") else None
        now = self.now()
        if choice.day_turns_ago >= len(self.dates):
            return TimeIssue.INVALID
        if choice.day is None:
            for day in ("today", "tomorrow"):
                self.proposal = resolve_schedule(
                    now,
                    day,
                    choice.clock,
                    choice.timezone,
                    period,
                    received_at=(self.dates[0],),
                )
                if self.proposal:
                    break
            return TimeIssue.INVALID
        return (
            resolve_schedule(
                now,
                choice.day,
                choice.clock,
                choice.timezone,
                period,
                received_at=(self.dates[choice.day_turns_ago],),
            )
            or TimeIssue.INVALID
        )
