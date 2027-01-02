import pytest
from pydantic import ValidationError

from speaky_agent.domain.profile import Observation, Profile
from speaky_agent.runtimes.livekit.dto.onboarding import Facts, ReportedSkill

from .dialogue import state_for


def test_profile_preserves_normalized_reports_and_corrections() -> None:
    state = state_for("Поправка. В школе не учился, были курсы. На слух понимаю лучше.")
    state.profile = Profile(
        "A2",
        "переезд",
        experience="школа",
        self_reported_skills=(
            Observation("speaking", "weakness", "долго подбираю слова"),
            Observation("listening", "weakness", "не понимаю собеседника"),
        ),
    )
    corrected = ReportedSkill(
        skill="listening", assessment="strength", description="понимает устную речь"
    )
    result = state.answer(
        Facts(
            experience="курсы", remove_skills=[1], skills=[corrected, corrected]
        ).to_input()
    )
    assert result.changes == {
        "experience": "курсы",
        "self_reported_skills": [
            dict(
                skill="speaking",
                assessment="weakness",
                description="долго подбираю слова",
            ),
            corrected.model_dump(),
        ],
    }
    assert state.profile.level == "A2"


def test_retract_last_observation_without_replacement() -> None:
    state = state_for("Это не про меня")
    state.profile = Profile(
        None,
        None,
        self_reported_skills=(Observation("grammar", "strength", "правила"),),
    )
    assert state.answer(Facts(remove_skills=[0]).to_input()).changes == {
        "self_reported_skills": []
    }


def test_only_changed_values_are_sent_to_core() -> None:
    state = state_for(
        "Обращайтесь ко мне на вы. После шести, к осени хочу говорить свободнее."
    )
    state.profile = Profile(None, None, experience="курсы", preferred_address="вы")
    result = state.answer(
        Facts(
            experience="курсы",
            preferred_address="вы",
            availability="после 18:00",
            deadline="осень",
            desired_result="свободное общение",
        ).to_input()
    )
    assert result.changes == dict(
        availability="после 18:00", deadline="осень", desired_result="свободное общение"
    )


@pytest.mark.parametrize(
    "raw",
    [
        '{"level":"B3"}',
        '{"unknown":["trial"]}',
        '{"declined":["goal"]}',
        '{"unknown":["level"],"declined":["level"]}',
        '{"unknown":["level"],"level":"B1"}',
        '{"level":true}',
        '{"trial":"maybe"}',
        '{"experience":"  "}',
        '{"confirm_time":"yes"}',
        '{"remove_skills":[-1]}',
        '{"student_id":"somebody"}',
        '{"skills":[{"skill":"reading","assessment":"strength","description":"понимаю"}]}',
        '{"skills":[{"skill":"listening","assessment":"wish","description":"слушать"}]}',
        '{"skills":[{"skill":"grammar","assessment":"strength","description":"  "}]}',
    ],
)
def test_invalid_arguments_are_not_normalized_into_writes(raw: str) -> None:
    with pytest.raises(ValidationError):
        Facts.model_validate_json(raw)
