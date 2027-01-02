from typing import Protocol

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.onboarding import Action, Execution, Write
from speaky_agent.domain.profile import Profile
from speaky_agent.domain.trial import Lesson, Rejection, TrialWrite

from .scope import Scope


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
