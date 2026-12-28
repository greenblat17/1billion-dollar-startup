from importlib.resources import files

import speaky_agent
from speaky_agent.main import app, create_app


def test_agent_package_includes_migration() -> None:
    schema = files(speaky_agent).joinpath("infrastructure/persistence/schema.sql")
    assert schema.is_file()


def test_app_instances_do_not_share_overrides() -> None:
    first = create_app()
    second = create_app()
    assert first.dependency_overrides is not second.dependency_overrides
    assert first.state is not second.state
    assert first.state is not app.state
