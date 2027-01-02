import logging
import re
from datetime import UTC
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import TypeAdapter, ValidationError

from speaky_agent.domain.voice import (
    Control,
    Prepare,
    Stop,
    VoiceConflict,
    VoiceHistory,
)

from .auth import authorize
from .dependencies import Dependencies, context
from .dto.voice import ControlRequest, PrepareRequest, StopRequest
from .errors import error_response
from .requests import read_body

router = APIRouter(prefix="/internal/agent/v1")
HISTORY = TypeAdapter(VoiceHistory)
logger = logging.getLogger(__name__)


def _cursor(request: Request, key: str) -> int:
    values = request.query_params.getlist(key)
    if len(values) != 1 or not re.fullmatch(r"[0-9]{1,19}", values[0]):
        raise ValueError
    return int(values[0])


@router.get("/conversations/{conversation_id}/history")
async def history(
    request: Request, conversation_id: str, deps: Dependencies
) -> JSONResponse:
    ctx = context(request, str(uuid4()))
    if deps is None or deps.voice is None:
        return error_response(ctx, 503, "SERVICE_UNAVAILABLE")
    if error := authorize(ctx, request, deps.token):
        return error
    try:
        identifier = UUID(conversation_id)
        if str(identifier) != conversation_id:
            raise ValueError
    except ValueError:
        return error_response(ctx, 404, "NOT_FOUND")
    try:
        after = _cursor(request, "after_sequence_no")
        cutoff = _cursor(request, "to_sequence_no")
        if not after <= cutoff < 2**63:
            raise ValueError
    except ValueError:
        return error_response(ctx, 422, "INVALID_REQUEST")
    try:
        page = await deps.voice.history(ctx.student, identifier, after, cutoff)
        return JSONResponse(HISTORY.dump_python(page, mode="json"))
    except VoiceConflict:
        return error_response(ctx, 404, "NOT_FOUND")
    except TimeoutError:
        return error_response(ctx, 504, "UPSTREAM_TIMEOUT")
    except Exception as exc:
        logger.error("Voice history failed: %s", type(exc).__name__)
        return error_response(ctx, 503, "SERVICE_UNAVAILABLE")


@router.post("/voice-sessions")
async def prepare(request: Request, deps: Dependencies) -> JSONResponse:
    return await _handle(request, deps, None, PrepareRequest)


@router.get("/voice-sessions/{voice_session_id}")
async def get(
    request: Request, voice_session_id: str, deps: Dependencies
) -> JSONResponse:
    return await _handle(request, deps, voice_session_id, None)


@router.post("/voice-sessions/{voice_session_id}/control")
async def control(
    request: Request, voice_session_id: str, deps: Dependencies
) -> JSONResponse:
    return await _handle(request, deps, voice_session_id, ControlRequest)


@router.post("/voice-sessions/{voice_session_id}/end")
async def end(
    request: Request, voice_session_id: str, deps: Dependencies
) -> JSONResponse:
    return await _handle(request, deps, voice_session_id, StopRequest)


async def _handle(
    request: Request,
    deps: Dependencies,
    identifier: str | None,
    schema: type[PrepareRequest | ControlRequest | StopRequest] | None,
) -> JSONResponse:
    ctx = context(request, str(uuid4()))
    if deps is None or deps.voice is None:
        return error_response(ctx, 503, "SERVICE_UNAVAILABLE")
    if error := authorize(ctx, request, deps.token):
        return error
    data = None
    if schema:
        body = await read_body(request, deps)
        if isinstance(body, JSONResponse):
            return body
        try:
            data = schema.model_validate_json(body)
        except ValidationError:
            return error_response(ctx, 422, "INVALID_REQUEST")
        ctx = context(
            request,
            data.request_id if isinstance(data, PrepareRequest) else data.operation_id,
        )
    try:
        if isinstance(data, PrepareRequest):
            if data.student_id != ctx.student:
                return error_response(ctx, 403, "FORBIDDEN")
            reservation = await deps.voice.prepare(
                Prepare(**data.model_dump()), ctx.trace
            )
            binding = reservation.binding
            return JSONResponse(
                dict(
                    request_id=data.request_id,
                    voice_session_id=str(binding.voice_session_id),
                    connection_epoch=binding.connection_epoch,
                    room_name=binding.room_name,
                    participant_identity=binding.participant_identity,
                    conversation_id=str(reservation.conversation_id),
                    workflow_instance_id=str(reservation.workflow_instance_id),
                )
            )
        try:
            session_id = UUID(identifier or "")
        except ValueError:
            return error_response(ctx, 404, "NOT_FOUND")
        if str(session_id) != identifier:
            return error_response(ctx, 404, "NOT_FOUND")
        if data is not None:
            command = (
                Control(**data.model_dump())
                if isinstance(data, ControlRequest)
                else Stop(**data.model_dump())
            )
            await deps.voice.command(ctx.student, session_id, command)
            return JSONResponse(
                {"operation_id": data.operation_id},
                status_code=202 if isinstance(command, Stop) else 200,
            )
        state = await deps.voice.get(ctx.student, session_id)
        timer = None
        if state.as_of:
            timer = dict(
                elapsed_ms=state.elapsed_ms,
                running=state.status == "active",
                as_of=state.as_of.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            )
        return JSONResponse(
            dict(
                voice_session_id=identifier,
                lesson_id=state.lesson_id,
                conversation_id=str(state.conversation_id),
                connection_epoch=state.connection_epoch,
                agent_ready=state.agent_ready,
                status=state.status,
                termination_reason=state.termination_reason,
                timer=timer,
            )
        )
    except VoiceConflict as exc:
        return error_response(ctx, 404 if exc.code == "NOT_FOUND" else 409, exc.code)
    except TimeoutError:
        return error_response(ctx, 504, "UPSTREAM_TIMEOUT")
    except Exception as exc:
        logger.error("Voice API failed: %s", type(exc).__name__)
        return error_response(ctx, 503, "SERVICE_UNAVAILABLE")
