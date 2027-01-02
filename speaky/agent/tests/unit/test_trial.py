from datetime import UTC, datetime

import pytest

from speaky_agent.domain.profile import Profile, StudentContext
from speaky_agent.domain.trial import Schedule, TimeIssue, resolve_schedule
from speaky_agent.runtimes.livekit.dto.trial import TimeChoice
from speaky_agent.services.tools.trial import TrialTime

NOW = datetime(2030, 1, 1, 22, 30, tzinfo=UTC)


def test_tomorrow_depends_on_the_students_zone() -> None:
    assert resolve_schedule(
        NOW, "tomorrow", "07:00", "Europe/Moscow", "pm", received_at=(NOW,)
    ) == Schedule(datetime(2030, 1, 3, 16, tzinfo=UTC), "Europe/Moscow")
    assert resolve_schedule(
        NOW, "tomorrow", "07:15", "UTC", None, received_at=(NOW,)
    ) == Schedule(datetime(2030, 1, 2, 7, 15, tzinfo=UTC), "UTC")


@pytest.mark.parametrize("hour", [10, 11, 12])
def test_full_24_hour_clock_does_not_need_a_period(hour: int) -> None:
    assert resolve_schedule(
        NOW, "tomorrow", f"{hour}:30", "UTC", None, received_at=(NOW,)
    ) == Schedule(datetime(2030, 1, 2, hour, 30, tzinfo=UTC), "UTC")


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
    assert resolve_schedule(NOW, day, clock, zone, None, received_at=(NOW,)) is None


@pytest.mark.parametrize(
    "sources",
    [
        (None,),
        (datetime(2030, 1, 1, 20, 59),),
        (datetime(2030, 1, 1, 20, 59, tzinfo=UTC), NOW),
        (datetime(2029, 12, 31, 20, 59, tzinfo=UTC),),
    ],
    ids=["unknown", "naive", "different-local-days", "already-past"],
)
def test_uncertain_or_expired_tomorrow_needs_a_calendar_date(
    sources: tuple[datetime | None, ...],
) -> None:
    assert (
        resolve_schedule(
            NOW, "tomorrow", "07:00", "Europe/Moscow", "pm", received_at=sources
        )
        is None
    )


@pytest.mark.parametrize(
    ("clock", "period", "zone", "expected"),
    [
        ("07:00", "ambiguous", "Europe/Moscow", TimeIssue.PERIOD),
        ("07:00", "pm", None, TimeIssue.ZONE),
        ("19:30", "pm", "Europe/Moscow", TimeIssue.INVALID),
        (
            "19:30",
            "24h",
            "Europe/Moscow",
            Schedule(datetime(2030, 1, 3, 16, 30, tzinfo=UTC), "Europe/Moscow"),
        ),
        ("7", "pm", "Europe/Moscow", TimeIssue.INVALID),
        ("19:001", "24h", "UTC", TimeIssue.INVALID),
    ],
)
def test_clock_requires_an_unambiguous_valid_time(
    clock: str, period: str, zone: str | None, expected: TimeIssue | Schedule
) -> None:
    context = StudentContext(Profile(None, "travel"), (), trial="consented")
    trial = TrialTime(lambda: NOW, context, received_at=NOW)
    choice = TimeChoice.model_validate(
        dict(day="tomorrow", clock=clock, period=period, timezone=zone)
    )
    assert trial.resolve(choice.to_input()) == expected


def test_invalid_source_cannot_authorize_scheduling() -> None:
    context = StudentContext(Profile(None, "travel"), (), trial="consented")
    trial = TrialTime(lambda: NOW, context, received_at=NOW)
    assert (
        trial.resolve(
            TimeChoice(
                day="tomorrow",
                day_turns_ago=1,
                clock="19:00",
                period="24h",
                timezone="UTC",
            ).to_input()
        )
        == TimeIssue.INVALID
    )
    assert trial.confirm() == TimeIssue.INVALID
