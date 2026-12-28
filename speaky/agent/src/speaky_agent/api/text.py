import asyncio
import logging
import secrets
import traceback
from collections.abc import Awaitable
from dataclasses import dataclass, field
from typing import Annotated, assert_never
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from speaky_agent.api.dto.text import (
    CompletedResponse,
    Envelope,
    ErrorDetail,
    ErrorResponse,
    RunningResponse,
    TurnRequest,
)
from speaky_agent.domain.turn import Batch, Completed, Result, TurnError, TurnState
from speaky_agent.runtimes.text import TextRuntime

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/internal/agent/v1/text-turns")


@dataclass(frozen=True)
class TextDependencies:
    runtime: TextRuntime
    token: bytes = field(repr=False)
    io_timeout: float
    max_bytes: int


async def get_text_dependencies(request: Request) -> TextDependencies | None:
    return request.app.state.text


Dependencies = Annotated[TextDependencies | None, Depends(get_text_dependencies)]


@dataclass(frozen=True)
class RequestContext:
    request_id: str
    student: str
    trace: str

    def error(self, status: int, code: str, *, terminal: bool = False) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            content=ErrorResponse(
                request_id=self.request_id or str(uuid4()),
                correlation_id=self.trace or str(uuid4()),
                error=ErrorDetail(
                    code=code,
                    message=code.lower().replace("_", " "),
                    retryable=not terminal
                    and (status >= 500 or code == "TURN_IN_PROGRESS"),
                ),
            ).model_dump(mode="json"),
        )

    def authorize(self, request: Request, token: bytes) -> JSONResponse | None:
        headers = request.headers
        if (
            request.url.scheme != "https"
            or len(headers.getlist("authorization")) != 1
            or not secrets.compare_digest(
                headers.get("authorization", "").encode(), b"Bearer " + token
            )
        ):
            return self.error(401, "UNAUTHENTICATED")
        if (
            not self.request_id
            or not self.student
            or not self.trace
            or len(headers.getlist("X-Student-ID")) != 1
            or len(headers.getlist("X-Correlation-ID")) != 1
        ):
            return self.error(400, "INVALID_REQUEST")
        return None

    def response(self, result: Result) -> JSONResponse:
        match result:
            case Completed():
                body = CompletedResponse.from_domain(
                    result, request_id=self.request_id, student_id=self.student
                )
                return JSONResponse(body.model_dump(mode="json"))
            case TurnState.RUNNING:
                running = RunningResponse(
                    request_id=self.request_id, student_id=self.student
                )
                return JSONResponse(running.model_dump(mode="json"), status_code=202)
            case TurnState.FAILED:
                return self.error(500, "INTERNAL_ERROR", terminal=True)
            case TurnError.FORBIDDEN:
                return self.error(403, "FORBIDDEN")
            case TurnError.MISSING:
                return self.error(404, "NOT_FOUND")
            case TurnError.CONFLICT:
                return self.error(409, "IDEMPOTENCY_CONFLICT")
            case TurnError.BUSY:
                return self.error(409, "TURN_IN_PROGRESS")
            case TurnError.UNAVAILABLE:
                return self.error(503, "SERVICE_UNAVAILABLE")
            case TurnError.TIMEOUT:
                return self.error(504, "UPSTREAM_TIMEOUT")
        assert_never(result)

    async def execute(self, operation: Awaitable[Result]) -> JSONResponse:
        try:
            result = await operation
        except TimeoutError:
            return self.error(504, "UPSTREAM_TIMEOUT")
        except Exception as exc:
            frames = traceback.walk_tb(exc.__traceback__)
            logger.error(
                "Unexpected text turn failure: %s\n%s",
                type(exc).__name__,
                "\n".join(
                    f"{frame.f_code.co_qualname}:{line}" for frame, line in frames
                ),
            )
            return self.error(500, "INTERNAL_ERROR")
        return self.response(result)


def context(request: Request, request_id: str = "") -> RequestContext:
    return RequestContext(
        request_id,
        request.headers.get("X-Student-ID", ""),
        request.headers.get("X-Correlation-ID", ""),
    )


@router.get("/{request_id:path}")
async def lookup(request: Request, request_id: str, deps: Dependencies) -> JSONResponse:
    ctx = context(request, request_id)
    if deps is None:
        return ctx.error(503, "SERVICE_UNAVAILABLE")
    if error := ctx.authorize(request, deps.token):
        return error
    return await ctx.execute(deps.runtime.lookup(ctx.student, request_id))


async def read_body(
    request: Request, deps: TextDependencies
) -> bytearray | JSONResponse:
    body = bytearray()
    try:
        async with asyncio.timeout(deps.io_timeout):
            async for part in request.stream():
                if len(body) + len(part) > deps.max_bytes:
                    return context(request).error(422, "VALIDATION_ERROR")
                body.extend(part)
    except TimeoutError:
        return context(request).error(504, "UPSTREAM_TIMEOUT")
    return body


@router.post("")
async def submit(request: Request, deps: Dependencies) -> JSONResponse:
    if deps is None:
        return context(request).error(503, "SERVICE_UNAVAILABLE")
    body = await read_body(request, deps)
    if isinstance(body, JSONResponse):
        return body
    try:
        envelope = Envelope.model_validate_json(body)
    except ValidationError:
        return context(request).error(400, "INVALID_REQUEST")
    ctx = context(request, envelope.request_id)
    if error := ctx.authorize(request, deps.token):
        return error
    try:
        turn = TurnRequest.model_validate_json(body).to_domain()
    except ValidationError as exc:
        if any(e["type"] in ("string_too_short", "too_short") for e in exc.errors()):
            return ctx.error(422, "VALIDATION_ERROR")
        return ctx.error(400, "INVALID_REQUEST")
    if ctx.student != turn.student_id:
        return ctx.error(403, "FORBIDDEN")
    if isinstance(turn.input, Batch) and len(set(turn.input.messages)) != len(
        turn.input.messages
    ):
        return ctx.error(422, "VALIDATION_ERROR")
    return await ctx.execute(deps.runtime.run(turn, ctx.trace))
