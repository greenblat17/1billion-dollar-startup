from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID


@dataclass(frozen=True)
class HistoryItem:
    role: Literal["user", "assistant"]
    text: str
    received_at: datetime | None = None


@dataclass(frozen=True)
class ToolExchange:
    call_id: str
    operation_id: UUID
    name: Literal["save_goal", "record_profile"]
    arguments: str
    confirmed: bool


type ConversationItem = HistoryItem | ToolExchange
