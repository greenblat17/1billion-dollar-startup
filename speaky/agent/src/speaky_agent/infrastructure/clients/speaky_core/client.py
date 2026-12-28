from urllib.parse import quote

import httpx2
from pydantic import ValidationError

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.profile import Profile

from .dto import Context


class CoreClient:
    def __init__(self, client: httpx2.AsyncClient):
        self.client = client

    async def context(self, student_id: StudentID, correlation_id: str) -> Profile:
        path = f"/internal/core/v1/students/{quote(student_id, safe='')}/context"
        try:
            response = await self.client.get(
                path,
                headers={
                    "X-Student-ID": student_id,
                    "X-Correlation-ID": correlation_id,
                },
            )
            if response.status_code == 504:
                raise TimeoutError
            if response.status_code != 200:
                raise ConnectionError
            data = Context.model_validate_json(response.content)
            if data.student_id != student_id:
                raise ConnectionError
            return Profile(
                data.current_cefr, data.goal.original_text if data.goal else None
            )
        except httpx2.TimeoutException:
            raise TimeoutError from None
        except (httpx2.HTTPError, ValidationError):
            raise ConnectionError from None
