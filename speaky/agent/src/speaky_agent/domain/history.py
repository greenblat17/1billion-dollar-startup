from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from .onboarding import Category


@dataclass(frozen=True)
class HistoryItem:
    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True)
class GoalExchange:
    call_id: str
    operation_id: UUID
    category: Category
    confirmed: bool


type ConversationItem = HistoryItem | GoalExchange
