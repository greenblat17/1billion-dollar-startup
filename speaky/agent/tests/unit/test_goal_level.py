import pytest

from speaky_agent.runtimes.livekit.onboarding import Facts

from .dialogue import state_for


@pytest.mark.parametrize(
    "text",
    [
        "Для работы хочу B1",
        "Хочу дойти до В1.",
        "У коллеги С1, тоже хочу так.",
        "Для работы, я B1, а коллега А1.",
        "Для работы, я В1, а цель C1.",
        "На работе у коллеги B1",
        "Для работы мой ориентир B1",
        "У меня B1 или A2.",
        "Для работы, я B1?",
        "Для работы, я не B1.",
        "Для работы, я B1 не подтверждал.",
        "Для работы, я A2.",
        "My target level is B1.",
        "Для работы, я B1, а коллега A1.",
    ],
)
def test_goal_without_clear_new_self_assessment_keeps_profile(text: str) -> None:
    _, answer = state_for(text).answer(
        Facts(category="work", goal_quote=text, level="B1")
    )
    assert not answer.changes


def test_goal_level_does_not_replace_explicit_retraction_or_other_changes() -> None:
    text = "Для работы. Школа. Мой уровень B1 больше не актуален."
    state = state_for(text)
    _, answer = state.answer(
        Facts(
            category="work",
            goal_quote="Для работы",
            level="retract",
            level_quote="больше не актуален",
            experience="Школа",
        )
    )
    assert answer.changes == {"experience": "Школа", "self_reported_cefr": None}
    assert answer.outcomes == {"level": "unknown"}


def test_goal_with_a_single_cyrillic_self_assessment() -> None:
    state = state_for("Для работы, мой уровень с1.")
    _, answer = state.answer(
        Facts(category="work", goal_quote="Для работы", level="C1", level_quote="с1")
    )
    assert answer.changes == {"self_reported_cefr": "C1"}
