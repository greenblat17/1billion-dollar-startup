from datetime import UTC, datetime

import pytest

from speaky_agent.domain.trial import Schedule, resolve_schedule

NOW = datetime(2030, 1, 1, 22, 30, tzinfo=UTC)


def test_tomorrow_depends_on_the_students_zone() -> None:
    assert resolve_schedule(NOW, "tomorrow", "7", "Europe/Moscow", "pm") == Schedule(
        datetime(2030, 1, 3, 16, tzinfo=UTC), "Europe/Moscow"
    )
    assert resolve_schedule(NOW, "tomorrow", "07:15", "UTC", None) == Schedule(
        datetime(2030, 1, 2, 7, 15, tzinfo=UTC), "UTC"
    )


@pytest.mark.parametrize("hour", [10, 11, 12])
def test_full_24_hour_clock_does_not_need_a_period(hour: int) -> None:
    assert resolve_schedule(NOW, "tomorrow", f"{hour}:30", "UTC", None) == Schedule(
        datetime(2030, 1, 2, hour, 30, tzinfo=UTC), "UTC"
    )


@pytest.mark.parametrize(
    ("day", "clock", "zone"),
    [
        ("tomorrow", "7", "Europe/Moscow"),
        ("tomorrow", "19", ""),
        ("tomorrow", "19", "Unknown/City"),
        ("today", "22:30", "UTC"),
        ("2030-03-31", "02:30", "Europe/Berlin"),
        ("2030-10-27", "02:30", "Europe/Berlin"),
    ],
)
def test_ambiguous_invalid_or_past(day: str, clock: str, zone: str) -> None:
    assert resolve_schedule(NOW, day, clock, zone, None) is None
