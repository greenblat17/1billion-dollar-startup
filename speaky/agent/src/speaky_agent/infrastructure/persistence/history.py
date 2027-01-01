from dataclasses import dataclass
from hashlib import sha256
from typing import get_args

from speaky_agent.domain.history import (
    HistoryItem,
    Question,
    QuestionTopic,
)
from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.profile import QuestionStatus, Topic, TrialState
from speaky_agent.domain.trial import Schedule

from .database import Database


@dataclass(frozen=True)
class PostgresHistoryRepository:
    database: Database

    async def history(
        self, student_id: StudentID
    ) -> tuple[list[HistoryItem], dict[Topic, QuestionStatus], TrialState]:
        async with self.database.transaction() as db:
            rows = await db.execute(
                """SELECT m.role, m.body, t.received_at, t.question_outcomes, t.asked_topics, t.trial_decision,
                          m.question_topic,m.question_digest,m.proposed_at,m.proposed_zone,
                          row_number() OVER (PARTITION BY t.id, m.role ORDER BY m.sequence_no DESC)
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
            events: dict[Topic, QuestionStatus] = {}
            trial: TrialState = "intro"
            for (
                role,
                text,
                received_at,
                outcomes,
                topics,
                decision,
                topic,
                digest,
                proposed_at,
                proposed_zone,
                position,
            ) in await rows.fetchall():
                if role == "assistant":
                    question = None
                    if (
                        topic in get_args(QuestionTopic)
                        and digest == sha256(text.encode()).digest()
                    ):
                        proposal = (
                            Schedule(proposed_at, proposed_zone)
                            if proposed_at
                            else None
                        )
                        candidate = Question(topic, proposal)
                        if candidate.asked_topics == topics:
                            question = candidate
                            if topic in ("trial", "trial_practice") and trial in (
                                "intro",
                                "offered",
                            ):
                                trial = "offered"
                            elif topic in (
                                "experience",
                                "level",
                                "strength",
                                "weakness",
                            ):
                                events.setdefault(topic, "asked")
                    history.append(HistoryItem(role, text, question=question))
                    continue
                history.append(HistoryItem(role, text, received_at))
                if position != 1:
                    continue
                events.update(outcomes)
                if decision is not None:
                    trial = decision
            return history, events, trial
