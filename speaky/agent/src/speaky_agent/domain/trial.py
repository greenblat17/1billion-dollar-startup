import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .ids import WorkflowID


@dataclass(frozen=True)
class Schedule:
    starts_at: datetime
    timezone: str
    duration_minutes: int = 20


@dataclass(frozen=True)
class TrialWrite:
    operation_id: UUID
    schedule: Schedule


@dataclass(frozen=True)
class Lesson:
    lesson_id: str
    schedule: Schedule
    status: Literal["scheduled", "in_progress"]


type Rejection = Literal["LESSON_CONFLICT", "VALIDATION_ERROR", "TRIAL_USED"]


@dataclass(frozen=True)
class Booking:
    workflow_id: WorkflowID
    command: TrialWrite
    lesson_id: str | None
    final_message_id: str | None
    completed_at: datetime | None


def resolve_schedule(
    now: datetime,
    day: str,
    clock: str,
    timezone: str,
    period: str | None,
    *,
    quoted_at: tuple[datetime | None, ...],
) -> Schedule | None:
    try:
        zone = ZoneInfo(timezone)
        if day in ("today", "tomorrow"):
            dates: set[date] = set()
            for source in quoted_at:
                if source is None or source.utcoffset() is None or source > now:
                    return None
                dates.add(source.astimezone(zone).date())
            if len(dates) != 1:
                return None
            local_day = dates.pop()
            if day == "tomorrow":
                local_day += timedelta(days=1)
        else:
            local_day = date.fromisoformat(day)
        if not re.fullmatch(r"[0-9]{1,2}(:[0-9]{2})?", clock):
            return None
        hour, _, minute = clock.partition(":")
        h = int(hour)
        if period:
            if not 1 <= h <= 12 or period not in ("am", "pm"):
                return None
            h = h % 12 + (12 if period == "pm" else 0)
        elif 1 <= h <= 12 and not (len(hour) == 2 and minute):
            return None
        local = datetime.combine(local_day, time(h, int(minute or 0)), zone)
        # Both nonexistent and repeated wall times have distinct fold offsets.
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            return None
        instant = local.astimezone(UTC)
        return Schedule(instant, timezone) if instant > now else None
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        return None
