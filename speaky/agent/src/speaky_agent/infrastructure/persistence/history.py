from dataclasses import dataclass

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.ids import StudentID

from .database import Database


@dataclass(frozen=True)
class PostgresHistoryRepository:
    database: Database

    async def history(self, student_id: StudentID) -> list[HistoryItem]:
        async with self.database.transaction() as db:
            rows = await db.execute(
                """SELECT role, body FROM agent.messages m JOIN agent.text_turns t ON t.id=m.turn_id
                   WHERE t.student_id=%s AND t.status='completed' ORDER BY sequence_no""",
                (student_id,),
            )
            return [HistoryItem(role, text) for role, text in await rows.fetchall()]
