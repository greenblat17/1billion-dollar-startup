from dataclasses import dataclass
from typing import Literal
from uuid import UUID


@dataclass(frozen=True)
class HistoryItem:
    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True)
class ToolExchange:
    call_id: str
    operation_id: UUID
    name: Literal["save_goal", "record_profile"]
    arguments: str
    confirmed: bool


type ConversationItem = HistoryItem | ToolExchange
