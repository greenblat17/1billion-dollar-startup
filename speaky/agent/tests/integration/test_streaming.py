import psycopg
import pytest
from pydantic import SecretStr

from speaky_agent.domain.profile import Profile
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.runtimes.livekit.session import LiveKit

from ..provider import Provider
from .helpers import URL, Controlled, batch, client, outputs


@pytest.mark.parametrize("ending", ["stop", "length", "error", "eof", "provider_error"])
def test_stream_completion(database: str, db: psycopg.Connection, ending: str) -> None:
    core = Controlled()
    transport = Provider(ending)
    model = LiveKit(OpenRouter(SecretStr("synthetic"), "synthetic", 5, 1, transport))
    api = client(database, core, model=model, timeout=15)
    response = api.post(URL, json=batch("stream"))
    read = api.get(URL + "/stream")
    replay = api.post(URL, json=batch("stream"))
    assert transport.closed and len(transport.requests) == (
        4 if ending == "stop" else 3
    )
    status = db.execute("SELECT status FROM agent.text_turns").fetchall()
    if ending == "stop":
        assert response.status_code == read.status_code == replay.status_code == 200
        assert response.json() == read.json() == replay.json()
        assert status == [("completed",)]
        assert outputs(db, "stream") == response.json()["messages"]
        assert [item["text"] for item in outputs(db, "stream")] == ["new reply"]
    else:
        assert response.status_code == read.status_code == replay.status_code == 500
        assert status == [("failed",)]
        assert not outputs(db, "stream")
        assert not replay.json()["error"]["retryable"]
        next_api = client(database, core)
        assert next_api.post(URL, json=batch("next")).status_code == 200
        assert core.calls == [(Profile("A1", "A"), [])]
