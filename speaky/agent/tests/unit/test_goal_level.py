import pytest

from speaky_agent.domain.onboarding import ProfileAnswer, include_goal_level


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
    assert include_goal_level(None, text, "A2") is None


def test_goal_level_does_not_replace_explicit_retraction_or_other_changes() -> None:
    text = "Для работы. Мой уровень B1."
    original = ProfileAnswer(
        "{}", {"self_reported_cefr": None}, {"level": "unknown"}, None
    )
    assert include_goal_level(original, text, "A2") is original
    answer = ProfileAnswer("{}", {"experience": "школа"}, {}, "declined")
    assert include_goal_level(answer, text, "A2") == ProfileAnswer(
        "{}", {"experience": "школа", "self_reported_cefr": "B1"}, {}, "declined"
    )


def test_goal_with_a_single_cyrillic_self_assessment() -> None:
    answer = include_goal_level(None, "Для работы, мой уровень с1.", None)
    assert answer and answer.changes == {"self_reported_cefr": "C1"}
