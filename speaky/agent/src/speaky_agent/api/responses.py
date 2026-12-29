import logging
import traceback
from collections.abc import Awaitable
from typing import assert_never

from fastapi.responses import JSONResponse

from speaky_agent.api.dto.text import (
    CompletedResponse,
    DeliveryResponse,
    RunningResponse,
)
from speaky_agent.domain.delivery import Receipt
from speaky_agent.domain.turn import Completed, Result, TurnError, TurnState

from .dependencies import RequestContext
from .errors import error_response

logger = logging.getLogger(__name__)


def response(ctx: RequestContext, result: Result | Receipt) -> JSONResponse:
    match result:
        case Receipt():
            delivery = DeliveryResponse(
                delivery_id=result.delivery_id, message_id=result.message_id
            )
            return JSONResponse(delivery.model_dump(mode="json"))
        case Completed():
            body = CompletedResponse.from_domain(
                result, request_id=ctx.request_id, student_id=ctx.student
            )
            return JSONResponse(body.model_dump(mode="json"))
        case TurnState.RUNNING:
            running = RunningResponse(request_id=ctx.request_id, student_id=ctx.student)
            return JSONResponse(running.model_dump(mode="json"), status_code=202)
        case TurnState.FAILED:
            return error_response(ctx, 500, "INTERNAL_ERROR", terminal=True)
        case TurnError.FORBIDDEN:
            return error_response(ctx, 403, "FORBIDDEN")
        case TurnError.MISSING:
            return error_response(ctx, 404, "NOT_FOUND")
        case TurnError.CONFLICT:
            return error_response(ctx, 409, "IDEMPOTENCY_CONFLICT")
        case TurnError.BUSY:
            return error_response(ctx, 409, "TURN_IN_PROGRESS")
        case TurnError.UNAVAILABLE:
            return error_response(ctx, 503, "SERVICE_UNAVAILABLE")
        case TurnError.TIMEOUT:
            return error_response(ctx, 504, "UPSTREAM_TIMEOUT")
    assert_never(result)


async def execute(
    ctx: RequestContext, operation: Awaitable[Result | Receipt]
) -> JSONResponse:
    try:
        result = await operation
    except TimeoutError:
        return error_response(ctx, 504, "UPSTREAM_TIMEOUT")
    except Exception as exc:
        frames = traceback.walk_tb(exc.__traceback__)
        logger.error(
            "Unexpected text API failure: %s\n%s",
            type(exc).__name__,
            "\n".join(f"{frame.f_code.co_qualname}:{line}" for frame, line in frames),
        )
        return error_response(ctx, 500, "INTERNAL_ERROR")
    return response(ctx, result)
