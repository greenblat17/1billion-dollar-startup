from uuid import uuid4

from fastapi.responses import JSONResponse

from speaky_agent.api.dto.text import (
    ErrorDetail,
    ErrorResponse,
)

from .dependencies import RequestContext


def error_response(
    ctx: RequestContext, status: int, code: str, *, terminal: bool = False
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content=ErrorResponse(
            request_id=ctx.request_id or str(uuid4()),
            correlation_id=ctx.trace or str(uuid4()),
            error=ErrorDetail(
                code=code,
                message=code.lower().replace("_", " "),
                retryable=not terminal
                and (status >= 500 or code == "TURN_IN_PROGRESS"),
            ),
        ).model_dump(mode="json"),
    )
