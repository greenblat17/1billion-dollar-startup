from dataclasses import dataclass
from typing import Protocol

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.profile import Profile


class Core(Protocol):
    async def context(self, student_id: str, correlation_id: str) -> Profile: ...


class HistoryRepository(Protocol):
    async def history(self, student_id: str) -> list[HistoryItem]: ...


@dataclass(frozen=True)
class ContextService:
    core: Core
    history_repository: HistoryRepository

    async def load(
        self, student_id: str, correlation_id: str
    ) -> tuple[Profile, list[HistoryItem]]:
        profile = await self.core.context(student_id, correlation_id)
        history = await self.history_repository.history(student_id)
        return profile, history
