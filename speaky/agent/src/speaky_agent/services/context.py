from dataclasses import dataclass
from typing import Protocol

from speaky_agent.domain.history import ConversationItem
from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.profile import Profile, StudentContext

from .onboarding import GoalCore


class Core(GoalCore, Protocol):
    async def context(self, student_id: StudentID, correlation_id: str) -> Profile: ...


class HistoryRepository(Protocol):
    async def history(self, student_id: StudentID) -> list[ConversationItem]: ...


@dataclass(frozen=True)
class ContextService:
    core: Core
    history_repository: HistoryRepository

    async def load(self, student_id: StudentID, correlation_id: str) -> StudentContext:
        profile = await self.core.context(student_id, correlation_id)
        history = await self.history_repository.history(student_id)
        return StudentContext(profile, tuple(history))
