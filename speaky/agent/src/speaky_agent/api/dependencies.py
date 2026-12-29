from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request

from speaky_agent.domain.delivery import Receipt
from speaky_agent.domain.ids import RequestID, StudentID
from speaky_agent.domain.turn import TurnError
from speaky_agent.runtimes.text import TextRuntime


@dataclass(frozen=True)
class TextDependencies:
    runtime: TextRuntime
    record_delivery: Callable[[Receipt], Awaitable[Receipt | TurnError]]
    token: bytes = field(repr=False)
    io_timeout: float
    max_bytes: int


async def get_text_dependencies(request: Request) -> TextDependencies | None:
    return request.app.state.text


Dependencies = Annotated[TextDependencies | None, Depends(get_text_dependencies)]


@dataclass(frozen=True)
class RequestContext:
    request_id: RequestID
    student: StudentID
    trace: str


def context(request: Request, request_id: str = "") -> RequestContext:
    return RequestContext(
        RequestID(request_id),
        StudentID(request.headers.get("X-Student-ID", "")),
        request.headers.get("X-Correlation-ID", ""),
    )
