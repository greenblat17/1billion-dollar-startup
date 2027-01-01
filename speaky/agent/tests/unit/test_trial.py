from datetime import UTC, datetime

import pytest

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.profile import Profile, StudentContext
from speaky_agent.domain.trial import Schedule, resolve_schedule
from speaky_agent.runtimes.livekit.onboarding import Facts
from speaky_agent.runtimes.livekit.trial import TimeChoice, TimeIssue, TrialTime

from .dialogue import state_for

NOW = datetime(2030, 1, 1, 22, 30, tzinfo=UTC)


def test_tomorrow_depends_on_the_students_zone() -> None:
    assert resolve_schedule(
        NOW, "tomorrow", "07:00", "Europe/Moscow", "pm", quoted_at=(NOW,)
    ) == Schedule(datetime(2030, 1, 3, 16, tzinfo=UTC), "Europe/Moscow")
    assert resolve_schedule(
        NOW, "tomorrow", "07:15", "UTC", None, quoted_at=(NOW,)
    ) == Schedule(datetime(2030, 1, 2, 7, 15, tzinfo=UTC), "UTC")


@pytest.mark.parametrize("hour", [10, 11, 12])
def test_full_24_hour_clock_does_not_need_a_period(hour: int) -> None:
    assert resolve_schedule(
        NOW, "tomorrow", f"{hour}:30", "UTC", None, quoted_at=(NOW,)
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
    assert resolve_schedule(NOW, day, clock, zone, None, quoted_at=(NOW,)) is None


@pytest.mark.parametrize(
    ("quoted", "expected"),
    [
        ("19:00", Schedule(datetime(2030, 1, 3, 16, tzinfo=UTC), "Europe/Moscow")),
        ("19:30", TimeIssue.INVALID),
        ("19:001", TimeIssue.INVALID),
    ],
)
def test_hour_only_extraction_must_preserve_student_minutes(
    quoted: str, expected: Schedule | str
) -> None:
    context = StudentContext(Profile(None, "в жизни"), (), trial="consented")
    tool = TrialTime(
        lambda: NOW, context, f"завтра в {quoted} по Москве", received_at=NOW
    )
    state = state_for(tool.text)
    state.booking = tool
    state.trial = "consented"
    resolved = state.schedule(
        Facts(
            invalid_time=quoted == "19:001",
            schedule=TimeChoice(
                day="tomorrow",
                day_quote="завтра",
                clock="19:00",
                clock_quote="19:00",
                period="24h",
                timezone="Europe/Moscow",
                zone_quote="по Москве",
            ),
        )
    )
    assert resolved == expected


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
    history = tuple(HistoryItem("user", "завтра в 7", source) for source in sources)
    context = StudentContext(Profile(None, "в жизни"), history, trial="consented")
    tool = TrialTime(lambda: NOW, context, "вечером по Москве", received_at=NOW)
    resolved = tool.resolve(
        TimeChoice(
            day="tomorrow",
            day_quote="завтра в 7",
            clock="07:00",
            clock_quote="7",
            timezone="Europe/Moscow",
            zone_quote="Москве",
            period="pm",
            period_quote="вечером",
        )
    )
    assert resolved == TimeIssue.INVALID


def test_today_does_not_roll_forward_while_waiting_for_the_model() -> None:
    received = datetime(2030, 1, 1, 20, 58, tzinfo=UTC)
    context = StudentContext(Profile(None, "в жизни"), (), trial="consented")
    tool = TrialTime(
        lambda: NOW, context, "сегодня в 23:59 по Москве", received_at=received
    )
    resolved = tool.resolve(
        TimeChoice(
            day="today",
            day_quote="сегодня",
            clock="23:59",
            clock_quote="23:59",
            period="24h",
            timezone="Europe/Moscow",
            zone_quote="по Москве",
        )
    )
    assert resolved == TimeIssue.INVALID


@pytest.mark.parametrize(
    ("text", "quote", "expected"),
    [
        ("утром", "утром", False),
        ("не вечером", "вечером", False),
        ("утром или вечером", "утром или вечером", False),
        ("утром или вечером", "вечером", False),
        ("вечером или утром", "вечером", False),
        ("вечером", "вечер", False),
        ("вечером", "вечером", True),
        ("7 вечера", "7 вечера", True),
        ("7pm", "pm", True),
        ("7 p.m.", "p.m.", True),
    ],
)
def test_period_needs_the_students_matching_words(
    text: str, quote: str, expected: bool
) -> None:
    context = StudentContext(Profile(None, "в жизни"), (), trial="consented")
    tool = TrialTime(
        lambda: NOW, context, f"завтра в 7 по Москве, {text}", received_at=NOW
    )
    verdict = {
        ("вечером", "вечером"): "choice",
        ("7 вечера", "7 вечера"): "choice",
        ("7pm", "pm"): "choice",
        ("7 p.m.", "p.m."): "choice",
    }.get((text, quote), "invalid")
    state = state_for(tool.text)
    state.booking = tool
    state.trial = "consented"
    resolved = state.schedule(
        Facts(
            invalid_time=verdict == "invalid",
            schedule=TimeChoice(
                day="tomorrow",
                day_quote="завтра",
                clock="07:00",
                clock_quote="7",
                timezone="Europe/Moscow",
                zone_quote="Москве",
                period="pm",
                period_quote=quote,
            ),
        )
    )
    if expected:
        assert resolved == Schedule(
            datetime(2030, 1, 3, 16, tzinfo=UTC), "Europe/Moscow"
        )
    else:
        assert isinstance(resolved, TimeIssue)
