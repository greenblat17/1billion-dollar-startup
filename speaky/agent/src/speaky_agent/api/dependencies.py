from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request

from speaky_agent.domain.ids import RequestID, StudentID
from speaky_agent.runtimes.text import TextRuntime
from speaky_agent.services.voice import VoiceSessions

from .dto.text import RequestContext


@dataclass(frozen=True)
class TextDependencies:
    runtime: TextRuntime
    token: bytes = field(repr=False)
    io_timeout: float
    max_bytes: int
    voice: VoiceSessions | None = None


async def get_text_dependencies(request: Request) -> TextDependencies | None:
    return request.app.state.text


Dependencies = Annotated[TextDependencies | None, Depends(get_text_dependencies)]


def context(request: Request, request_id: str = "") -> RequestContext:
    return RequestContext(
        RequestID(request_id),
        StudentID(request.headers.get("X-Student-ID", "")),
        request.headers.get("X-Correlation-ID", ""),
    )
