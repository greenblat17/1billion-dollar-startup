from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from .trial import Schedule

Topic = Literal["experience", "level", "strength", "weakness"]
InvitationTopic = Literal["trial", "trial_practice"]
QuestionTopic = Literal[
    Topic,
    InvitationTopic,
    "other",
    "confirm_time",
    "wording",
    "schedule",
    "continuation",
]


@dataclass(frozen=True)
class Question:
    topic: QuestionTopic
    proposal: Schedule | None = None

    def __post_init__(self) -> None:
        if (self.topic == "confirm_time") != (self.proposal is not None):
            raise ValueError("Only a time confirmation has a proposed schedule")

    @property
    def asked_topics(self) -> list[Topic | InvitationTopic]:
        if self.topic in (
            "other",
            "confirm_time",
            "schedule",
            "wording",
            "continuation",
        ):
            return []
        return [self.topic]


@dataclass(frozen=True)
class HistoryItem:
    role: Literal["user", "assistant"]
    text: str
    received_at: datetime | None = None
    question: Question | None = None
