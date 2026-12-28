import pytest
from fastapi.testclient import TestClient

from speaky_agent.main import create_app


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "https://agent:synthetic-secret@localhost/speaky",
        "postgresql://agent:synthetic-secret@localhost:invalid/speaky",
        "postgresql://agent:synthetic-secret@localhost/speaky?unknown_option=1",
        "postgresql://",
    ],
)
def test_invalid_database_url_prevents_startup(
    monkeypatch: pytest.MonkeyPatch, url: str | None
) -> None:
    if url is None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL", url)

    with (
        pytest.raises(RuntimeError, match="DATABASE_URL") as error,
        TestClient(create_app()),
    ):
        pytest.fail("The Agent started with an invalid DATABASE_URL")

    assert "synthetic-secret" not in str(error.value)
    assert error.value.__suppress_context__
