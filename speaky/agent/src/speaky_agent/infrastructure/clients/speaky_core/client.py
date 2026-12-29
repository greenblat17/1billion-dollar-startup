import asyncio
from datetime import UTC
from urllib.parse import quote

import httpx2
from pydantic import ValidationError

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.onboarding import (
    Action,
    Execution,
    GoalWrite,
    WriteFailed,
)
from speaky_agent.domain.profile import Profile
from speaky_agent.services.context import Scope

from .dto import Context, GoalSaved, NotFound, Operation, Running


def _execution(grant: Execution) -> dict[str, str | int]:
    return {
        "execution_id": str(grant.turn_id),
        "execution_epoch": grant.epoch,
        "lease_expires_at": grant.expires_at.astimezone(UTC)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z"),
    }


def _headers(scope: Scope) -> dict[str, str]:
    return {"X-Student-ID": scope.student, "X-Correlation-ID": scope.correlation_id}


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
                data.current_cefr,
                data.goal.original_text if data.goal else None,
                data.goal.category_id if data.goal else None,
            )
        except httpx2.TimeoutException:
            raise TimeoutError from None
        except (httpx2.HTTPError, ValidationError):
            raise ConnectionError from None

    async def execution(self, scope: Scope, action: Action, grant: Execution) -> None:
        path = f"/internal/core/v1/students/{quote(scope.student, safe='')}/execution"
        key = f"{grant.turn_id}:{action}"
        body = {"operation_id": key, "action": action, "execution": _execution(grant)}
        for attempt in range(2):
            if action != "release":
                scope.check_active()
            try:
                response = await self.client.put(
                    path, headers=_headers(scope), json=body
                )
                if response.status_code != 200:
                    raise WriteFailed
                ack = Operation.model_validate_json(response.content)
                if ack.student_id != scope.student or ack.operation_id != key:
                    raise WriteFailed
                return
            except httpx2.HTTPError:
                if attempt:
                    raise WriteFailed from None
            except ValidationError:
                raise WriteFailed from None

    async def save(self, scope: Scope, write: GoalWrite, grant: Execution) -> bool:
        if scope.student != write.student:
            raise WriteFailed
        path = f"/internal/core/v1/students/{quote(scope.student, safe='')}/goal"
        key = str(write.operation_id)
        body = {
            "operation_id": key,
            "category_id": write.category,
            "original_text": write.text,
            "execution": _execution(grant),
        }
        scope.check_active()
        try:
            response = await self.client.put(path, headers=_headers(scope), json=body)
        except httpx2.HTTPError:
            response = None
        return await self._result(scope, write, response)

    async def lookup_goal(self, scope: Scope, write: GoalWrite) -> bool:
        return await self._result(scope, write, None)

    async def _result(
        self, scope: Scope, write: GoalWrite, response: httpx2.Response | None
    ) -> bool:
        key = str(write.operation_id)
        if write.student != scope.student:
            raise WriteFailed
        try:
            if (
                response is None
                or response.status_code >= 500
                or response.status_code == 202
            ):
                response = await self._lookup(scope, key, response)
                if response.status_code == 404:
                    absent = NotFound.model_validate_json(response.content)
                    if absent.correlation_id != scope.correlation_id:
                        raise WriteFailed
                    return False
            if response.status_code != 200:
                raise WriteFailed
            saved = GoalSaved.model_validate_json(response.content)
        except (httpx2.HTTPError, ValidationError):
            raise WriteFailed from None
        if (
            saved.student_id != scope.student
            or saved.operation_id != key
            or saved.goal.category_id != write.category
            or saved.goal.original_text != write.text
        ):
            raise WriteFailed
        return True

    async def _lookup(
        self, scope: Scope, key: str, response: httpx2.Response | None
    ) -> httpx2.Response:
        # The enclosing turn deadline bounds polling. An inconclusive read
        # never permits a new write.
        while True:
            if response is not None and response.status_code == 202:
                pending = Running.model_validate_json(response.content)
                if pending.student_id != scope.student or pending.operation_id != key:
                    raise WriteFailed
                await asyncio.sleep(0.25)
            scope.check_active()
            response = await self.client.get(
                f"/internal/core/v1/operations/{key}", headers=_headers(scope)
            )
            if response.status_code != 202:
                return response
