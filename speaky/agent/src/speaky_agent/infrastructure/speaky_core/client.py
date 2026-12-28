from typing import Literal
from urllib.parse import quote

import httpx2
from pydantic import ValidationError

from speaky_agent.runtimes.text import ContractModel, Profile


class Goal(ContractModel):
    goal_id: str
    category_id: str
    original_text: str


class Context(ContractModel):
    student_id: str
    current_cefr: Literal["A1", "A2", "B1", "B2", "C1"] | None
    goal: Goal | None


class CoreClient:
    def __init__(self, client: httpx2.AsyncClient):
        self.client = client

    async def context(self, student_id: str, correlation_id: str) -> Profile:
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
