from datetime import datetime
from urllib.parse import quote

import httpx2
from pydantic import ValidationError

from speaky_agent.domain.onboarding import Execution, WriteFailed
from speaky_agent.domain.voice import VoiceJob, VoiceResult
from speaky_agent.services.scope import Scope

from .client import CoreClient, execution_payload, scope_headers
from .dto import ResultAck, StartAck, VoiceAck


class RejectedSignal(WriteFailed):
    """Core has definitively rejected a mutation for this connection."""


class VoiceCore(CoreClient):
    async def signal(
        self,
        scope: Scope,
        job: VoiceJob,
        epoch: int,
        grant: Execution,
        *,
        ready: bool | None = None,
    ) -> datetime | None:
        session_id = str(job.binding.voice_session_id)
        action = "started" if ready is None else "agent-ready"
        key = (
            f"{session_id}:{epoch}:{action}"
            if ready is None
            else f"{session_id}:{epoch}:ready:{int(ready)}"
        )
        path = f"/internal/core/v1/lessons/{quote(job.lesson_id, safe='')}/{action}"
        body: dict[str, object] = dict(
            operation_id=key,
            voice_session_id=session_id,
            connection_epoch=epoch,
            execution=execution_payload(grant),
        )
        if ready is None:
            body["conversation_id"] = str(job.conversation_id)
        else:
            body["ready"] = ready
        for attempt in range(2):
            scope.check_active()
            try:
                response = await self.client.post(
                    path, json=body, headers=scope_headers(scope)
                )
                if response.status_code >= 500 and not attempt:
                    continue
                if response.status_code in (403, 409):
                    raise RejectedSignal
                if response.status_code != 200:
                    raise WriteFailed
                if ready is not None:
                    if (
                        VoiceAck.model_validate_json(response.content).operation_id
                        != key
                    ):
                        raise WriteFailed
                    return None
                ack = StartAck.model_validate_json(response.content)
                if (
                    ack.operation_id != key
                    or ack.voice_session_id != session_id
                    or ack.connection_epoch != epoch
                ):
                    raise WriteFailed
                return ack.started_at
            except httpx2.HTTPError:
                if attempt:
                    raise WriteFailed from None
            except ValidationError:
                raise WriteFailed from None
        raise WriteFailed

    async def deliver(self, result: VoiceResult) -> None:
        payload = dict(
            result_id=result.result_id,
            student_id=result.student,
            lesson_id=result.lesson_id,
            voice_session_id=str(result.session_id),
            conversation_id=str(result.conversation_id),
            termination_reason=result.termination_reason,
            duration_seconds=result.duration_seconds,
            workflow_status=result.workflow_status,
            end_stage=result.end_stage,
            required_stages_completed=result.required_stages_completed,
            completed_stages=result.completed_stages,
            farewell_delivered=result.farewell_delivered,
            transcript_complete=result.transcript_complete,
            transcript_to_sequence_no=result.transcript_to_sequence_no,
        )
        try:
            response = await self.client.post(
                "/internal/core/v1/lesson-results",
                json=payload,
                headers={
                    "X-Student-ID": result.student,
                    "X-Correlation-ID": result.trace,
                },
            )
            if (
                response.status_code != 200
                or ResultAck.model_validate_json(response.content).result_id
                != result.result_id
            ):
                raise WriteFailed
        except (httpx2.HTTPError, ValidationError):
            raise WriteFailed from None
