from typing import Protocol
from uuid import UUID

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.voice import (
    Control,
    Prepare,
    Reservation,
    Session,
    Stop,
    VoiceHistory,
)


class VoiceSessions(Protocol):
    async def prepare(self, request: Prepare, trace: str) -> Reservation: ...

    async def get(self, student: StudentID, session_id: UUID) -> Session: ...

    async def command(
        self, student: StudentID, session_id: UUID, command: Control | Stop
    ) -> None: ...

    async def history(
        self, student: StudentID, conversation_id: UUID, after: int, cutoff: int
    ) -> VoiceHistory: ...
