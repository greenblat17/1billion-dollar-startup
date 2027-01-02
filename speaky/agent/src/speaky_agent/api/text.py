from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from speaky_agent.api.dto.text import (
    DeliveryRequest,
    TurnRequest,
)
from speaky_agent.domain.turn import (
    DuplicateMessage,
)

from .auth import authorize
from .dependencies import Dependencies, context
from .errors import error_response
from .requests import read_request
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
