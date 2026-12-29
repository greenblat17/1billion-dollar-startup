import json
from dataclasses import dataclass

from speaky_agent.domain.history import (
    ConversationItem,
    HistoryItem,
    ToolExchange,
    invitation_topic,
)
from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.profile import QuestionStatus, Topic, TrialState

from .database import Database


@dataclass(frozen=True)
class PostgresHistoryRepository:
    database: Database

    async def history(
        self, student_id: StudentID
    ) -> tuple[list[ConversationItem], dict[Topic, QuestionStatus], TrialState]:
        async with self.database.transaction() as db:
            rows = await db.execute(
                """SELECT m.role, m.body, t.received_at, t.id, t.goal_call_id, t.goal_category, t.goal_outcome,
                          t.profile_call_id, t.profile_arguments, t.profile_outcome,
                          t.profile_operation_id, t.question_outcomes, t.asked_topics, t.trial_decision,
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
            history: list[ConversationItem] = []
            events: dict[Topic, QuestionStatus] = {}
            trial: TrialState = "intro"
            for (
                role,
                text,
                received_at,
                key,
                call_id,
                category,
                outcome,
                profile_call,
                arguments,
                profile_outcome,
                profile_id,
                outcomes,
                topics,
                decision,
                position,
            ) in await rows.fetchall():
                if role == "assistant":
                    # Legacy turns stored planned topics. Never promote one to
                    # the newer practice invitation just because its text fits.
                    invitation = invitation_topic(text)
                    invited = invitation is not None and topics == [invitation]
                    question = None
                    if invited:
                        trial = "offered"
                    elif "?" in text:
                        for topic in topics:
                            if topic not in ("trial", "trial_practice"):
                                events.setdefault(topic, "asked")
                                if len(topics) == 1:
                                    question = topic
                    history.append(
                        HistoryItem(
                            role,
                            text,
                            invited_to_trial=invited,
                            profile_question=question,
                        )
                    )
                    continue
                history.append(HistoryItem(role, text, received_at))
                if position != 1:
                    continue
                events.update(outcomes)
                if decision is not None:
                    trial = decision
                if profile_call:
                    history.append(
                        ToolExchange(
                            profile_call,
                            profile_id or key,
                            "record_profile",
                            arguments,
                            outcome in (None, "confirmed")
                            and profile_outcome in (None, "confirmed"),
                        )
                    )
                elif call_id:
                    history.append(
                        ToolExchange(
                            call_id,
                            key,
                            "save_goal",
                            json.dumps({"category": category}),
                            outcome == "confirmed",
                        )
                    )
            return history, events, trial
