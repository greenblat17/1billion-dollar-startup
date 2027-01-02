from typing import Protocol

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.profile import (
    QuestionOutcomes,
    StudentContext,
    TrialState,
)

from .core import Core


class HistoryRepository(Protocol):
    async def history(
        self, student_id: StudentID
    ) -> tuple[list[HistoryItem], TrialState, QuestionOutcomes]: ...


class ContextService:
    def __init__(self, core: Core, history_repository: HistoryRepository) -> None:
        self.core = core
        self.history_repository = history_repository

    async def load(self, student_id: StudentID, correlation_id: str) -> StudentContext:
        profile = await self.core.context(student_id, correlation_id)
        history, trial, outcomes = await self.history_repository.history(student_id)
        return StudentContext(profile, tuple(history), trial, outcomes)
