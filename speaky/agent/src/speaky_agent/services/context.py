import asyncio
from dataclasses import dataclass
from typing import Protocol

from speaky_agent.domain.history import ConversationItem
from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.onboarding import Action, Execution, Write
from speaky_agent.domain.profile import (
    Profile,
    QuestionStatus,
    StudentContext,
    Topic,
    TrialState,
)
from speaky_agent.domain.trial import Lesson, Rejection, TrialWrite


@dataclass(frozen=True)
class Scope:
    student: StudentID
    correlation_id: str
    deadline: float
    owner: asyncio.Task[object]

    def check_active(self) -> None:
        if self.owner.cancelling() or self.owner.done():
            raise asyncio.CancelledError
        if asyncio.get_running_loop().time() >= self.deadline:
            raise TimeoutError


class Core(Protocol):
    async def context(self, student_id: StudentID, correlation_id: str) -> Profile: ...
    async def execution(
        self, scope: Scope, action: Action, grant: Execution
    ) -> None: ...
    async def current_trial(self, scope: Scope) -> Lesson | None: ...
    async def trial_result(self, scope: Scope, write: TrialWrite) -> Lesson | None: ...
    async def schedule_trial(
        self, scope: Scope, write: TrialWrite, grant: Execution
    ) -> Lesson | Rejection | None: ...
    async def lookup(self, scope: Scope, write: Write) -> bool: ...
    async def save(self, scope: Scope, write: Write, grant: Execution) -> bool:
        """Return False only for confirmed absence after a lost response."""
        ...


class HistoryRepository(Protocol):
    async def history(
        self, student_id: StudentID
    ) -> tuple[list[ConversationItem], dict[Topic, QuestionStatus], TrialState]: ...


class ContextService:
    def __init__(self, core: Core, history_repository: HistoryRepository) -> None:
        self.core = core
        self.history_repository = history_repository

    async def load(self, student_id: StudentID, correlation_id: str) -> StudentContext:
        profile = await self.core.context(student_id, correlation_id)
        history, events, trial = await self.history_repository.history(student_id)
        return StudentContext(profile, tuple(history), events, trial)
