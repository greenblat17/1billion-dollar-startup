from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from typing import Literal
from uuid import UUID

from .ids import StudentID
from .profile import (
    ProfileChanges,
    QuestionStatus,
    Topic,
    TrialDecision,
)


class Stage(IntEnum):
    ASK_GOAL = 0
    GOAL_KNOWN = 1


Category = Literal[
    "work", "study", "travel", "relocation", "exams", "everyday", "other"
]
Action = Literal["register", "renew", "release"]


@dataclass(frozen=True)
class Execution:
    turn_id: UUID
    epoch: int
    expires_at: datetime


@dataclass(frozen=True)
class GoalWrite:
    student: StudentID
    operation_id: UUID
    category: Category
    text: str


class WriteFailed(Exception):
    """The runtime cannot confirm the write to the student."""


@dataclass(frozen=True)
class ProfileWrite:
    student: StudentID
    operation_id: UUID
    changes: ProfileChanges


@dataclass(frozen=True)
class ProfileAnswer:
    arguments: str | None
    changes: ProfileChanges
    outcomes: dict[Topic, QuestionStatus]
    trial_decision: TrialDecision | None


type Write = GoalWrite | ProfileWrite
