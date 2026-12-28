from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class HistoryItem:
    role: Literal["user", "assistant"]
    text: str
