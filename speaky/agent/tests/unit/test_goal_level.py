import pytest

from speaky_agent.domain.profile import SelfAssessment
from speaky_agent.runtimes.livekit.dto.onboarding import Facts

from .dialogue import state_for


@pytest.mark.parametrize("level", ["A1", "B1", "B2", "C1", "C2", "from_scratch"])
def test_normalized_self_assessment_does_not_require_a_literal_level(
    level: SelfAssessment,
) -> None:
    state = state_for("Для работы. Уровень назову своими словами.")
    answer = state.answer(Facts(category="work", level=level).to_input())
    assert answer.changes == {"self_reported_cefr": level}


def test_goal_update_preserves_level_unless_retracted() -> None:
    state = state_for("Для работы. Оценка больше не актуальна.")
    assert not state.answer(Facts(category="work").to_input()).changes
    assert state.answer(
        Facts(category="work", level="retract", experience="школа").to_input()
    ).changes == {"experience": "школа", "self_reported_cefr": None}
