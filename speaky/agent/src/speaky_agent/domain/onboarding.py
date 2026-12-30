import re
from dataclasses import dataclass, replace
from datetime import datetime
from enum import IntEnum
from typing import Literal
from uuid import UUID

from .ids import StudentID
from .profile import (
    ProfileChanges,
    QuestionStatus,
    SelfAssessment,
    Topic,
    TrialDecision,
    normalize_cefr_tokens,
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


def include_goal_level(
    answer: ProfileAnswer | None, text: str, current: SelfAssessment | None
) -> ProfileAnswer | None:
    # A model can choose save_goal even when the student gives two facts.
    # Only recover a standalone first-person declaration, never the target level.
    if answer and (
        "self_reported_cefr" in answer.changes or "level" in answer.outcomes
    ):
        return answer
    text = normalize_cefr_tokens(text)
    levels = re.findall(r"\b[ABC][12]\b", text, re.IGNORECASE)
    if len(levels) != 1 or not re.search(
        r"(?:^|[.,;!\n])\s*(?:я|у меня|мой уровень|my level is|i am|i['’]m)"
        r"\s+[ABC][12]\s*(?:$|[.,;!\n])",
        text,
        re.IGNORECASE,
    ):
        return answer
    level = levels[0].upper()
    if level == current:
        return answer
    base = answer or ProfileAnswer(None, {}, {}, None)
    changes = base.changes.copy()
    changes["self_reported_cefr"] = level
    return replace(base, changes=changes)


type Write = GoalWrite | ProfileWrite
