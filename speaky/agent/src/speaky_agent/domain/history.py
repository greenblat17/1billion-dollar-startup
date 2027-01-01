import json
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from .trial import Schedule


@dataclass(frozen=True)
class ToolCall:
    name: str
    call_id: str
    arguments: str


@dataclass(frozen=True)
class ToolExchange:
    call: ToolCall
    output: str


def tool_output(code: str, **data: object) -> str:
    success = code in ("SAVED", "CONFIRMED")
    return json.dumps(dict(success=success, code=code, data=data), ensure_ascii=False)


@dataclass(frozen=True)
class HistoryItem:
    role: Literal["user", "assistant"]
    text: str
    received_at: datetime | None = None
    proposal: Schedule | None = None
    delivery_complete: bool = True
    exchanges: tuple[ToolExchange, ...] = ()
