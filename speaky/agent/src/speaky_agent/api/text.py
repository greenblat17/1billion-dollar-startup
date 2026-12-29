import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from speaky_agent.api.dto.text import (
    DeliveryRequest,
    Envelope,
    StudentRequest,
    TurnRequest,
)
from speaky_agent.domain.turn import (
    DuplicateMessage,
)

from .auth import authorize
from .dependencies import Dependencies, RequestContext, TextDependencies, context
from .errors import error_response
from .responses import execute

router = APIRouter(prefix="/internal/agent/v1")


@router.get("/text-turns/{request_id:path}")
async def lookup(request: Request, request_id: str, deps: Dependencies) -> JSONResponse:
    ctx = context(request, request_id)
    if deps is None:
        return error_response(ctx, 503, "SERVICE_UNAVAILABLE")
    if error := authorize(ctx, request, deps.token):
        return error
    return await execute(ctx, deps.runtime.lookup(ctx.student, ctx.request_id))


async def read_body(
    request: Request, deps: TextDependencies
) -> bytearray | JSONResponse:
    body = bytearray()
    try:
        async with asyncio.timeout(deps.io_timeout):
            async for part in request.stream():
                if len(body) + len(part) > deps.max_bytes:
                    return error_response(context(request), 422, "VALIDATION_ERROR")
                body.extend(part)
    except TimeoutError:
        return error_response(context(request), 504, "UPSTREAM_TIMEOUT")
    return body


async def read_request[T: StudentRequest](
    request: Request, deps: TextDependencies, schema: type[T]
) -> tuple[RequestContext, T] | JSONResponse:
    body = await read_body(request, deps)
    if isinstance(body, JSONResponse):
        return body
    try:
        envelope = Envelope.model_validate_json(body)
    except ValidationError:
        return error_response(context(request), 400, "INVALID_REQUEST")
    ctx = context(request, envelope.request_id)
    if error := authorize(ctx, request, deps.token):
        return error
    try:
        data = schema.model_validate_json(body)
    except ValidationError as exc:
        if any(e["type"] in ("string_too_short", "too_short") for e in exc.errors()):
            return error_response(ctx, 422, "VALIDATION_ERROR")
        return error_response(ctx, 400, "INVALID_REQUEST")
    if ctx.student != data.student_id:
        return error_response(ctx, 403, "FORBIDDEN")
    return ctx, data


@router.post("/text-turns")
async def submit(request: Request, deps: Dependencies) -> JSONResponse:
    if deps is None:
        return error_response(context(request), 503, "SERVICE_UNAVAILABLE")
    parsed = await read_request(request, deps, TurnRequest)
    if isinstance(parsed, JSONResponse):
        return parsed
    ctx, data = parsed
    try:
        turn = data.to_domain()
    except DuplicateMessage:
        return error_response(ctx, 422, "VALIDATION_ERROR")
    return await execute(ctx, deps.runtime.run(turn, ctx.trace))


@router.post("/delivery-acks")
async def acknowledge(request: Request, deps: Dependencies) -> JSONResponse:
    if deps is None:
        return error_response(context(request), 503, "SERVICE_UNAVAILABLE")
    parsed = await read_request(request, deps, DeliveryRequest)
    if isinstance(parsed, JSONResponse):
        return parsed
    ctx, data = parsed
    if data.final_message_id is not None and data.final_message_id != data.message_id:
        return error_response(ctx, 403, "FORBIDDEN")
    try:
        receipt = data.to_domain()
    except ValueError:
        return error_response(ctx, 400, "INVALID_REQUEST")
    return await execute(ctx, deps.runtime.acknowledge(receipt))
