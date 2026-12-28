from dataclasses import dataclass

from .history import ConversationItem


@dataclass(frozen=True)
class Profile:
    level: str | None
    goal: str | None


@dataclass(frozen=True)
class StudentContext:
    profile: Profile
    history: tuple[ConversationItem, ...]
