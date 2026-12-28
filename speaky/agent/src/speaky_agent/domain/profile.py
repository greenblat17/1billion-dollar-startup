from dataclasses import dataclass

from .history import HistoryItem


@dataclass(frozen=True)
class Profile:
    level: str | None
    goal: str | None


@dataclass(frozen=True)
class StudentContext:
    profile: Profile
    history: tuple[HistoryItem, ...]
