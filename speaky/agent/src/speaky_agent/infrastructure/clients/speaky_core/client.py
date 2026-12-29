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
    ProfileWrite,
    Write,
    WriteFailed,
)
from speaky_agent.domain.profile import Profile
from speaky_agent.domain.trial import Lesson, Rejection, TrialWrite
from speaky_agent.services.context import Scope

from .dto import (
    CurrentTrial,
    GoalSaved,
    NotFound,
    Operation,
    ProfileSaved,
    Running,
    Snapshot,
    TrialRejected,
    TrialSaved,
)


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
        path = f"/internal/core/v1/students/{quote(student_id, safe='')}/profile"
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
            snapshot = Snapshot.model_validate_json(response.content)
            data = snapshot.context
            profile = snapshot.profile
            if data.student_id != student_id:
                raise ConnectionError
            return Profile(
                data.current_cefr,
                data.goal.original_text if data.goal else None,
                data.goal.category_id if data.goal else None,
                self_reported_cefr=profile.self_reported_cefr,
                self_reported_skills=profile.self_reported_skills,
                experience=profile.experience,
                preferred_address=profile.preferred_address,
                desired_result=profile.desired_result,
                deadline=profile.deadline,
                availability=profile.availability,
            )
        except httpx2.TimeoutException:
            raise TimeoutError from None
        except (httpx2.HTTPError, ValidationError):
            raise ConnectionError from None

    async def execution(self, scope: Scope, action: Action, grant: Execution) -> None:
        path = f"/internal/core/v1/students/{quote(scope.student, safe='')}/execution"
        key = f"{grant.turn_id}:{action}"
        if action == "renew":
            key += f":{grant.expires_at.isoformat()}"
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

    async def save(self, scope: Scope, write: Write, grant: Execution) -> bool:
        if scope.student != write.student:
            raise WriteFailed
        path = f"/internal/core/v1/students/{quote(scope.student, safe='')}"
        body: dict[str, object] = {
            "operation_id": str(write.operation_id),
            "execution": _execution(grant),
        }
        scope.check_active()
        try:
            if isinstance(write, GoalWrite):
                body.update(category_id=write.category, original_text=write.text)
                response = await self.client.put(
                    path + "/goal", headers=_headers(scope), json=body
                )
            else:
                body.update(changes=write.changes)
                response = await self.client.patch(
                    path + "/profile", headers=_headers(scope), json=body
                )
        except httpx2.HTTPError:
            response = None
        return await self._result(scope, write, response)

    async def lookup(self, scope: Scope, write: Write) -> bool:
        return await self._result(scope, write, None)

    async def _result(
        self, scope: Scope, write: Write, response: httpx2.Response | None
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
                resource = (
                    "profile-operations"
                    if isinstance(write, ProfileWrite)
                    else "operations"
                )
                response = await self._lookup(scope, resource, key, response)
                if response.status_code == 404:
                    absent = NotFound.model_validate_json(response.content)
                    if absent.correlation_id != scope.correlation_id:
                        raise WriteFailed
                    return False
            if response.status_code != 200:
                raise WriteFailed
            if isinstance(write, ProfileWrite):
                result = ProfileSaved.model_validate_json(response.content)
                snapshot = result.profile.model_dump(mode="json")
                if (
                    result.student_id != scope.student
                    or result.operation_id != key
                    or any(snapshot.get(k) != v for k, v in write.changes.items())
                ):
                    raise WriteFailed
                return True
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
        self, scope: Scope, resource: str, key: str, response: httpx2.Response | None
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
                f"/internal/core/v1/{resource}/{key}", headers=_headers(scope)
            )
            if response.status_code != 202:
                return response

    async def current_trial(self, scope: Scope) -> Lesson | None:
        path = f"/internal/core/v1/students/{quote(scope.student, safe='')}/trial"
        try:
            response = await self.client.get(path, headers=_headers(scope))
            if _missing(scope, response):
                return None
            response.raise_for_status()
            current = CurrentTrial.model_validate_json(response.content, strict=True)
            if current.student_id != scope.student or response.status_code != 200:
                raise WriteFailed
            return current.lesson.domain()
        except (httpx2.HTTPError, ValidationError):
            raise WriteFailed from None

    async def trial_result(self, scope: Scope, write: TrialWrite) -> Lesson | None:
        try:
            response = await self.client.get(
                f"/internal/core/v1/trial-operations/{write.operation_id}",
                headers=_headers(scope),
            )
            if _missing(scope, response):
                return None
            return _scheduled(scope, write, response)
        except (httpx2.HTTPError, ValidationError):
            raise WriteFailed from None

    async def schedule_trial(
        self, scope: Scope, write: TrialWrite, grant: Execution
    ) -> Lesson | Rejection | None:
        path = f"/internal/core/v1/students/{quote(scope.student, safe='')}/trial"
        scope.check_active()
        try:
            response = await self.client.put(
                path,
                headers=_headers(scope),
                json={
                    "operation_id": str(write.operation_id),
                    "execution": _execution(grant),
                    "starts_at": write.schedule.starts_at.astimezone(UTC)
                    .isoformat()
                    .replace("+00:00", "Z"),
                    "timezone": write.schedule.timezone,
                    "duration_minutes": write.schedule.duration_minutes,
                },
            )
        except httpx2.HTTPError:
            return await self.trial_result(scope, write)
        if response.status_code >= 500:
            return await self.trial_result(scope, write)
        try:
            if response.status_code in (409, 422):
                result = TrialRejected.model_validate_json(
                    response.content, strict=True
                )
                if result.correlation_id != scope.correlation_id:
                    raise WriteFailed
                return result.error.code
            return _scheduled(scope, write, response)
        except ValidationError:
            raise WriteFailed from None


def _missing(scope: Scope, response: httpx2.Response) -> bool:
    if response.status_code != 404:
        return False
    if (
        NotFound.model_validate_json(response.content).correlation_id
        != scope.correlation_id
    ):
        raise WriteFailed
    return True


def _scheduled(scope: Scope, write: TrialWrite, response: httpx2.Response) -> Lesson:
    if response.status_code != 200:
        raise WriteFailed
    result = TrialSaved.model_validate_json(response.content, strict=True)
    lesson = result.lesson.domain()
    if (
        result.operation_id != str(write.operation_id)
        or result.student_id != scope.student
        or lesson.status != "scheduled"
        or lesson.schedule != write.schedule
    ):
        raise WriteFailed
    return lesson
