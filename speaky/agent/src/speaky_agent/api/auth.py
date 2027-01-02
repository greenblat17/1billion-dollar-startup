import secrets

from fastapi import Request
from fastapi.responses import JSONResponse

from speaky_agent.api.dto.text import RequestContext

from .errors import error_response


def authorize(
    ctx: RequestContext, request: Request, token: bytes
) -> JSONResponse | None:
    headers = request.headers
    if (
        request.url.scheme != "https"
        or len(headers.getlist("authorization")) != 1
        or not secrets.compare_digest(
            headers.get("authorization", "").encode(), b"Bearer " + token
        )
    ):
        return error_response(ctx, 401, "UNAUTHENTICATED")
    if (
        not ctx.request_id
        or not ctx.student
        or not ctx.trace
        or len(headers.getlist("X-Student-ID")) != 1
        or len(headers.getlist("X-Correlation-ID")) != 1
    ):
        return error_response(ctx, 400, "INVALID_REQUEST")
    return None
