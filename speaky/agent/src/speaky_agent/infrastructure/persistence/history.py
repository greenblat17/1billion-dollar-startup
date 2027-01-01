from dataclasses import dataclass
from hashlib import sha256

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.profile import (
    QuestionOutcomes,
    TrialState,
    apply_question_updates,
)
from speaky_agent.domain.trial import Schedule

from .database import Database


@dataclass(frozen=True)
class PostgresHistoryRepository:
    database: Database

    async def history(
        self, student_id: StudentID
    ) -> tuple[list[HistoryItem], TrialState, QuestionOutcomes]:
        async with self.database.transaction() as db:
            rows = await db.execute(
                """SELECT m.role, m.body, t.received_at, t.trial_decision,
                          t.question_outcomes, t.profile_outcome,
                          m.question_digest,m.proposed_at,m.proposed_zone,
                          NOT EXISTS (SELECT 1 FROM agent.messages part
                                      WHERE part.turn_id=t.id AND part.role='assistant'
                                      AND part.delivery_status IS DISTINCT FROM 'accepted')
                   FROM agent.messages m JOIN agent.text_turns t ON t.id=m.turn_id
                   WHERE t.student_id=%s AND (m.role='user' OR m.delivery_status='accepted')
                     AND (t.status='completed'
                       OR (t.status='failed' AND m.role='user' AND
                           (t.goal_outcome='confirmed' OR t.profile_outcome='confirmed'
                             OR t.trial_outcome IS NOT NULL OR t.trial_decision IS NOT NULL OR t.question_outcomes <> '{}')))
                   ORDER BY m.sequence_no""",
                (student_id,),
            )
            history: list[HistoryItem] = []
            trial: TrialState = "intro"
            outcomes: QuestionOutcomes = {}
            for (
                role,
                text,
                received_at,
                decision,
                updates,
                profile_outcome,
                digest,
                start,
                zone,
                complete,
            ) in await rows.fetchall():
                if role == "user":
                    history.append(HistoryItem(role, text, received_at))
                    if updates:
                        outcomes = apply_question_updates(
                            outcomes,
                            updates,
                            confirmed=profile_outcome in (None, "confirmed"),
                        )
                    if decision is not None:
                        trial = decision
                    continue
                proposal = None
                if start and zone and digest == sha256(text.encode()).digest():
                    proposal = Schedule(start, zone)
                history.append(
                    HistoryItem(
                        role, text, proposal=proposal, delivery_complete=complete
                    )
                )
            return history, trial, outcomes
