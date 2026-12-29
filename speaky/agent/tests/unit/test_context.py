import asyncio

import httpx2
import pytest

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.profile import Profile
from speaky_agent.infrastructure.clients.speaky_core.client import CoreClient


def test_context_uses_current_student_and_trace() -> None:
    def respond(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://core/internal/core/v1/students/A/profile"
        assert request.headers["X-Correlation-ID"] == "trace"
        assert request.headers["X-Student-ID"] == "A"
        return httpx2.Response(
            200,
            json={
                "profile": {"self_reported_cefr": "C2", "self_reported_skills": []},
                "context": {
                    "student_id": "A",
                    "current_cefr": "A2",
                    "goal": {
                        "goal_id": "1",
                        "category_id": "2",
                        "original_text": "travel",
                    },
                },
            },
        )

    async def read() -> Profile:
        async with httpx2.AsyncClient(
            base_url="https://core", transport=httpx2.MockTransport(respond)
        ) as http:
            return await CoreClient(http).context(StudentID("A"), "trace")

    assert asyncio.run(read()) == Profile("A2", "travel", "2", self_reported_cefr="C2")


@pytest.mark.parametrize(
    "data",
    [
        {"student_id": "B", "current_cefr": "A1", "goal": None},
        {"student_id": "A", "current_cefr": None},
    ],
)
def test_context_rejects_foreign_or_missing_facts(data: dict[str, str | None]) -> None:
    def respond(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "profile": {"self_reported_cefr": None, "self_reported_skills": []},
                "context": data,
            },
        )

    async def read() -> None:
        async with httpx2.AsyncClient(
            base_url="https://core", transport=httpx2.MockTransport(respond)
        ) as http:
            await CoreClient(http).context(StudentID("A"), "trace")

    with pytest.raises(ConnectionError):
        asyncio.run(read())
