import asyncio

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .auth import authorize
from .dependencies import TextDependencies, context
from .dto.text import Envelope, RequestContext, StudentRequest
from .errors import error_response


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
