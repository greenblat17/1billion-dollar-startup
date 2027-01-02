from importlib.resources import files

import migrations

from speaky_agent.main import app, create_app


def test_agent_package_includes_migration() -> None:
    root = files(migrations)
    assert root.joinpath("env.py").is_file()
    assert root.joinpath("versions/0001_initial_schema.py").is_file()
    assert root.joinpath("versions/0002_onboarding.py").is_file()
    assert root.joinpath("versions/0003_delivery.py").is_file()
    assert root.joinpath("versions/0004_profile.py").is_file()
    assert root.joinpath("versions/0005_trial_decision.py").is_file()
    assert root.joinpath("versions/0006_trial.py").is_file()
    assert root.joinpath("versions/0007_turn_received_at.py").is_file()
    assert root.joinpath("versions/0008_message_question.py").is_file()
    assert root.joinpath("versions/0009_profile_retry.py").is_file()
    assert root.joinpath("versions/0010_tool_history.py").is_file()
    assert root.joinpath("versions/0011_voice.py").is_file()


def test_app_instances_do_not_share_overrides() -> None:
    first = create_app()
    second = create_app()
    assert first.dependency_overrides is not second.dependency_overrides
    assert first.state is not second.state
    assert first.state is not app.state
