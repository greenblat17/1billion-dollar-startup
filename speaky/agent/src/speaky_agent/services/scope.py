import asyncio
from dataclasses import dataclass

from speaky_agent.domain.ids import StudentID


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
