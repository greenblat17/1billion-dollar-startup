import asyncio
import secrets
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from speaky_agent.runtimes.text import Batch, Completed, Outcome, TextRuntime, Turn

router = APIRouter(prefix="/internal/agent/v1/text-turns")
ERRORS = {
    "INVALID_REQUEST": 400,
    "UNAUTHENTICATED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "TURN_IN_PROGRESS": 409,
    "IDEMPOTENCY_CONFLICT": 409,
    "VALIDATION_ERROR": 422,
    "INTERNAL_ERROR": 500,
    "SERVICE_UNAVAILABLE": 503,
    "UPSTREAM_TIMEOUT": 504,
}


class Envelope(BaseModel):
    request_id: str


@router.post("")
@router.get("/{request_id:path}")
async def handle(request: Request) -> JSONResponse:
    request_id: str = request.path_params.get("request_id", "")
    runtime: TextRuntime | None = request.app.state.runtime
    trace = request.headers.get("X-Correlation-ID", "")
    student = request.headers.get("X-Student-ID", "")

    def error(code: str, *, terminal: bool = False) -> JSONResponse:
        status = ERRORS[code]
        return JSONResponse(
            status_code=status,
            content={
                "request_id": request_id or str(uuid4()),
                "correlation_id": trace or str(uuid4()),
                "error": {
                    "code": code,
                    "message": code.lower().replace("_", " "),
                    "retryable": not terminal
                    and (status >= 500 or code == "TURN_IN_PROGRESS"),
                },
            },
        )

    if runtime is None:
        return error("SERVICE_UNAVAILABLE")
    body = bytearray()
    if request.method == "POST":
        try:
            async with asyncio.timeout(request.app.state.io_timeout):
                async for part in request.stream():
                    if len(body) + len(part) > request.app.state.max_bytes:
                        return error("VALIDATION_ERROR")
                    body.extend(part)
        except TimeoutError:
            return error("UPSTREAM_TIMEOUT")
        try:
            request_id = Envelope.model_validate_json(body).request_id
        except ValidationError:
            return error("INVALID_REQUEST")
    headers = request.headers
    if (
        request.url.scheme != "https"
        or len(headers.getlist("authorization")) != 1
        or not secrets.compare_digest(
            headers.get("authorization", "").encode(),
            b"Bearer " + request.app.state.token,
        )
    ):
        return error("UNAUTHENTICATED")
    if (
        not request_id
        or not student
        or not trace
        or len(headers.getlist("X-Student-ID")) != 1
        or len(headers.getlist("X-Correlation-ID")) != 1
    ):
        return error("INVALID_REQUEST")

    turn = None
    if request.method == "POST":
        try:
            turn = Turn.model_validate_json(body)
        except ValidationError as exc:
            return error(
                "VALIDATION_ERROR"
                if any(
                    e["type"] in ("string_too_short", "too_short") for e in exc.errors()
                )
                else "INVALID_REQUEST"
            )
        request_id = turn.request_id
        if student != turn.student_id:
            return error("FORBIDDEN")
        if isinstance(turn.input, Batch) and len(set(turn.input.messages)) != len(
            turn.input.messages
        ):
            return error("VALIDATION_ERROR")

    try:
        result = (
            await runtime.run(turn, trace)
            if turn
            else await runtime.lookup(student, request_id)
        )
    except TimeoutError:
        return error("UPSTREAM_TIMEOUT")
    except Exception:
        return error("INTERNAL_ERROR")
    identity = {"request_id": request_id, "student_id": student}
    if isinstance(result, Completed):
        return JSONResponse(
            {
                **identity,
                **result.model_dump(mode="json"),
                "status": "completed",
                "workflow_instance_id": None,
                "final_message_id": None,
            }
        )
    if result == Outcome.RUNNING:
        return JSONResponse({**identity, "status": "running"}, status_code=202)
    if result == Outcome.CLOSED:
        return error("INTERNAL_ERROR", terminal=True)
    return error(result)
