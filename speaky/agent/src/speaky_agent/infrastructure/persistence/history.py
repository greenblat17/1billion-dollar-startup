from dataclasses import dataclass
from hashlib import sha256

from speaky_agent.domain.history import HistoryItem, ToolCall, ToolExchange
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
                """WITH turns AS (
                       SELECT t.*,
                           CASE WHEN (goal_outcome IS NULL OR goal_outcome='confirmed')
                                 AND (profile_outcome IS NULL OR profile_outcome='confirmed')
                                THEN facts_output_on_confirmation END AS facts_output
                       FROM agent.text_turns t WHERE student_id=%s
                   )
                   SELECT m.role, m.body, t.received_at, t.trial_decision,
                          t.question_outcomes, t.profile_outcome,
                          m.question_digest,m.proposed_at,m.proposed_zone,
                          NOT EXISTS (SELECT 1 FROM agent.messages part
                                      WHERE part.turn_id=t.id AND part.role='assistant'
                                      AND part.delivery_status IS DISTINCT FROM 'accepted'),
                          row_number() OVER (PARTITION BY t.id, m.role ORDER BY m.sequence_no DESC),
                          t.facts_tool_name, t.profile_call_id, t.profile_arguments,
                          t.facts_output,
                          trial.trial_call_id, trial.trial_arguments, trial.trial_output
                   FROM agent.messages m JOIN turns t ON t.id=m.turn_id
                   LEFT JOIN agent.text_turns trial ON trial.trial_call_turn_id=t.id
                       AND trial.student_id=t.student_id
                   WHERE (m.role='user' OR m.delivery_status='accepted')
                     AND (t.status='completed'
                       OR (t.status='failed' AND m.role='user' AND
                           (t.goal_outcome='confirmed' OR t.profile_outcome='confirmed'
                             OR t.facts_output IS NOT NULL OR trial.trial_output IS NOT NULL
                             OR t.trial_outcome IS NOT NULL
                             OR t.trial_decision IS NOT NULL OR t.question_outcomes <> '{}')))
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
                position,
                facts_name,
                facts_id,
                arguments,
                output,
                trial_id,
                trial_arguments,
                trial_output,
            ) in await rows.fetchall():
                if role == "user":
                    # Each command follows the last input of its batch, before any reply.
                    exchanges: list[ToolExchange] = []
                    if position == 1 and output is not None:
                        exchanges.append(
                            ToolExchange(
                                ToolCall(facts_name, facts_id, arguments), output
                            )
                        )
                    if position == 1 and trial_output is not None:
                        exchanges.append(
                            ToolExchange(
                                ToolCall(
                                    "schedule_trial_lesson", trial_id, trial_arguments
                                ),
                                trial_output,
                            )
                        )
                    history.append(
                        HistoryItem(role, text, received_at, exchanges=tuple(exchanges))
                    )
                    if position == 1 and updates:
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
