from fastapi.testclient import TestClient
from main import create_app
from sdk import Session


def test_turn():
    session = Session()
    completed = {}
    with TestClient(create_app(session, completed)) as client:
        for key, text, status, body in [
            ("a", "hi", 200, {"reply": "HI"}),
            ("a", "hi", 200, {"reply": "HI"}),
            ("b", "", 422, None),
            ("c", "offline", 503, {"detail": "unavailable"}),
        ]:
            response = client.post("/turn", json={"request_id": key, "text": text})
            assert response.status_code == status
            if body is not None:
                assert response.json() == body
            print(key, status, response.json())
    assert session.calls == ["hi", "offline"]
    assert completed == {"a": "HI"}
