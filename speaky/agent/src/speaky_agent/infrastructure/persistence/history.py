from dataclasses import dataclass

from speaky_agent.domain.history import ConversationItem, GoalExchange, HistoryItem
from speaky_agent.domain.ids import StudentID

from .database import Database


@dataclass(frozen=True)
class PostgresHistoryRepository:
    database: Database

    async def history(self, student_id: StudentID) -> list[ConversationItem]:
        async with self.database.transaction() as db:
            rows = await db.execute(
                """SELECT m.role, m.body, t.id, t.goal_call_id, t.goal_category, t.goal_outcome,
                          row_number() OVER (PARTITION BY t.id, m.role ORDER BY m.sequence_no DESC)
                   FROM agent.messages m JOIN agent.text_turns t ON t.id=m.turn_id
                   WHERE t.student_id=%s AND (m.role='user' OR m.delivery_status='accepted')
                     AND (t.status='completed'
                       OR (t.status='failed' AND t.goal_outcome='confirmed' AND m.role='user'))
                   ORDER BY m.sequence_no""",
                (student_id,),
            )
            history: list[ConversationItem] = []
            for (
                role,
                text,
                key,
                call_id,
                category,
                outcome,
                position,
            ) in await rows.fetchall():
                history.append(HistoryItem(role, text))
                # One tool pair follows the last input in its batch, before the reply.
                if role == "user" and position == 1 and call_id:
                    history.append(
                        GoalExchange(call_id, key, category, outcome == "confirmed")
                    )
            return history
