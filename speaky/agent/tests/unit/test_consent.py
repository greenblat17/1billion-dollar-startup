import pytest

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.profile import Profile, StudentContext, TrialAction, TrialState

PROFILE = Profile(None, "для поездок")
ACCEPTED = HistoryItem("assistant", "Давай попробуем?")
PARTIAL = HistoryItem("assistant", "Урок займёт 20 минут.", delivery_complete=False)


@pytest.mark.parametrize(
    "history", [(), (PARTIAL,), (ACCEPTED, HistoryItem("user", "Понятно"))]
)
def test_short_acceptance_needs_last_delivered_response(
    history: tuple[HistoryItem, ...],
) -> None:
    student = StudentContext(PROFILE, history)
    assert student.trial_decision("accept") is None
    assert student.trial_decision("request") == "consented"


@pytest.mark.parametrize(
    ("trial", "action", "expected"),
    [
        ("intro", None, None),
        ("intro", "accept", "consented"),
        ("consented", "decline", "declined"),
        ("consented", "stop", "stopped"),
        ("declined", "accept", None),
        ("stopped", "accept", None),
        ("declined", "request", "consented"),
        ("stopped", "resume", "intro"),
        ("declined", "resume", "intro"),
    ],
)
def test_only_explicit_actions_change_consent(
    trial: TrialState, action: TrialAction | None, expected: TrialState | None
) -> None:
    context = StudentContext(PROFILE, (ACCEPTED,), trial)
    assert context.trial_decision(action) == expected
