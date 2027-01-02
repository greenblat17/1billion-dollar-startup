from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .ids import WorkflowID


@dataclass(frozen=True)
class Schedule:
    starts_at: datetime
    timezone: str
    duration_minutes: int = 20

    @property
    def local_start(self) -> datetime:
        return self.starts_at.astimezone(ZoneInfo(self.timezone))


@dataclass(frozen=True)
class TrialWrite:
    operation_id: UUID
    schedule: Schedule


@dataclass(frozen=True)
class Lesson:
    lesson_id: str
    schedule: Schedule
    status: Literal["scheduled", "in_progress"]


class TimeIssue(StrEnum):
    INVALID = "Дата, время или часовой пояс не подтверждены"
    PERIOD = "Неизвестно, утро или вечер"
    ZONE = "Неизвестен часовой пояс"
    NOW = "Сейчас начать звонок нельзя. Попроси выбрать будущее время и указать часовой пояс. Нет данных о занятости или свободных слотах"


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
    received_at: tuple[datetime | None, ...],
) -> Schedule | None:
    try:
        zone = ZoneInfo(timezone)
        if day in ("today", "tomorrow"):
            dates: set[date] = set()
            for source in received_at:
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
        wall = time.fromisoformat(clock)
        if clock != wall.isoformat(timespec="minutes") or wall.tzinfo is not None:
            return None
        if period:
            if not 1 <= wall.hour <= 12 or period not in ("am", "pm"):
                return None
            wall = wall.replace(hour=wall.hour % 12 + (12 if period == "pm" else 0))
        local = datetime.combine(local_day, wall, zone)
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            return None
        instant = local.astimezone(UTC)
        return Schedule(instant, timezone) if instant > now else None
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        return None
