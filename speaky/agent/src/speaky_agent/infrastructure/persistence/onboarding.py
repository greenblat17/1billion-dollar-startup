from dataclasses import dataclass
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.onboarding import (
    Execution,
    GoalWrite,
    ProfileAnswer,
    ProfileWrite,
    Stage,
    Write,
)
from speaky_agent.domain.profile import AskedTopic
from speaky_agent.domain.turn import Claim

from .database import Database


@dataclass(frozen=True)
class PostgresOnboarding:
    database: Database
    lease: float

    async def _current(
        self, db: psycopg.AsyncConnection, claim: Claim
    ) -> tuple[str, Stage, Execution]:
        cursor = await db.execute(
            """SELECT t.student_id, c.onboarding_version, c.execution_epoch, t.expires_at
               FROM agent.text_turns t JOIN agent.conversations c USING (student_id)
               WHERE t.id=%s AND t.owner=%s AND t.status='running'
                 AND t.expires_at > clock_timestamp() FOR UPDATE""",
            (claim.turn_id, claim.owner),
        )
        row = await cursor.fetchone()
        if row is None:
            raise RuntimeError("Turn ownership expired")
        student, version, epoch, expires = row
        return student, Stage(version), Execution(claim.turn_id, epoch, expires)

    async def stage(self, claim: Claim) -> Stage:
        async with self.database.transaction() as db:
            _, stage, _ = await self._current(db, claim)
            return stage

    async def asked(self, claim: Claim, topics: tuple[AskedTopic, ...]) -> None:
        async with self.database.transaction() as db:
            await self._current(db, claim)
            await db.execute(
                "UPDATE agent.text_turns SET asked_topics=%s WHERE id=%s",
                (list(topics), claim.turn_id),
            )

    async def prepare(
        self,
        claim: Claim,
        goal: GoalWrite | None,
        answer: ProfileAnswer | None,
        call_id: str,
        expected: Stage,
    ) -> tuple[Execution, ProfileWrite | None]:
        async with self.database.transaction() as db:
            student, stage, execution = await self._current(db, claim)
            if stage != expected or (
                goal and (student != goal.student or claim.turn_id != goal.operation_id)
            ):
                raise RuntimeError("Stale goal write")
            profile = (
                ProfileWrite(StudentID(student), uuid4(), answer.changes)
                if answer and answer.changes
                else None
            )
            saved = await db.execute(
                """UPDATE agent.text_turns SET goal_category=%s, goal_text=%s,
                       goal_call_id=%s, goal_outcome=%s,
                       profile_call_id=%s, profile_arguments=%s, question_outcomes=%s, trial_decision=%s,
                       profile_operation_id=%s, profile_changes=%s, profile_outcome=%s
                   WHERE id=%s AND goal_category IS NULL AND profile_call_id IS NULL""",
                (
                    goal.category if goal else None,
                    goal.text if goal else None,
                    call_id if goal else None,
                    "prepared" if goal else None,
                    call_id if answer else None,
                    answer.arguments if answer else None,
                    Jsonb(answer.outcomes if answer else {}),
                    answer.trial_decision if answer else None,
                    profile.operation_id if profile else None,
                    Jsonb(profile.changes) if profile else None,
                    "prepared" if profile else None,
                    claim.turn_id,
                ),
            )
            if saved.rowcount != 1:
                raise RuntimeError("Onboarding command already prepared")
            if not goal and not profile:
                return execution, None
            await db.execute(
                "UPDATE agent.conversations SET execution_epoch=execution_epoch+1 WHERE student_id=%s",
                (student,),
            )
            return Execution(
                claim.turn_id, execution.epoch + 1, execution.expires_at
            ), profile

    async def renew(self, claim: Claim, expected: Stage) -> Execution:
        async with self.database.transaction() as db:
            _, stage, execution = await self._current(db, claim)
            if stage != expected:
                raise RuntimeError("Cannot renew after transition")
            cursor = await db.execute(
                """UPDATE agent.text_turns SET expires_at=clock_timestamp()+%s*interval '1 second'
                   WHERE id=%s AND expires_at > clock_timestamp() RETURNING expires_at""",
                (self.lease, claim.turn_id),
            )
            row = await cursor.fetchone()
            if row is None:
                raise RuntimeError("Cannot renew expired turn")
            return Execution(claim.turn_id, execution.epoch, row[0])

    async def begin_write(self, claim: Claim, expected: Stage, write: Write) -> None:
        async with self.database.transaction() as db:
            _, stage, _ = await self._current(db, claim)
            if stage != expected:
                raise RuntimeError("Stale goal write")
            if isinstance(write, ProfileWrite):
                changed = await db.execute(
                    """UPDATE agent.text_turns SET profile_outcome='pending'
                       WHERE id=%s AND profile_operation_id=%s AND profile_outcome='prepared'""",
                    (claim.turn_id, write.operation_id),
                )
            else:
                changed = await db.execute(
                    """UPDATE agent.text_turns SET goal_outcome='pending'
                       WHERE id=%s AND goal_outcome='prepared'""",
                    (claim.turn_id,),
                )
            if changed.rowcount != 1:
                raise RuntimeError("Missing prepared onboarding command")

    async def pending(self, claim: Claim) -> list[Write]:
        async with self.database.transaction() as db:
            student, _, _ = await self._current(db, claim)
            # Older versions recorded the payload but no outcome or SDK call ID.
            rows = await db.execute(
                """SELECT t.id, t.goal_category, t.goal_text
                   FROM agent.text_turns t JOIN agent.conversations c USING (student_id)
                   WHERE t.student_id=%s AND t.goal_category IS NOT NULL
                     AND (t.goal_outcome='pending' OR
                          (t.goal_outcome IS NULL AND c.goal_event IS DISTINCT FROM t.id))
                   ORDER BY (SELECT min(sequence_no) FROM agent.messages WHERE turn_id=t.id)""",
                (student,),
            )
            pending: list[Write] = [
                GoalWrite(StudentID(student), key, category, text)
                for key, category, text in await rows.fetchall()
            ]

            rows = await db.execute(
                """SELECT profile_operation_id, profile_changes FROM agent.text_turns
                   WHERE student_id=%s AND profile_outcome='pending'""",
                (student,),
            )
            pending.extend(
                ProfileWrite(StudentID(student), key, changes)
                for key, changes in await rows.fetchall()
            )
            return pending

    async def resolve(self, claim: Claim, write: Write, confirmed: bool) -> None:
        event = write.operation_id
        if isinstance(write, ProfileWrite):
            async with self.database.transaction() as db:
                student, _, _ = await self._current(db, claim)
                changed = await db.execute(
                    """UPDATE agent.text_turns SET profile_outcome=%s
                       WHERE student_id=%s AND profile_operation_id=%s AND profile_outcome='pending'""",
                    ("confirmed" if confirmed else "absent", student, event),
                )
                if changed.rowcount != 1:
                    raise RuntimeError("Missing pending profile command")
            return
        if confirmed:
            await self.confirm(claim, event)
            return
        async with self.database.transaction() as db:
            student, _, _ = await self._current(db, claim)
            await db.execute(
                """UPDATE agent.text_turns SET goal_outcome='absent'
                   WHERE student_id=%s AND id=%s AND goal_outcome IS DISTINCT FROM 'confirmed'""",
                (student, event),
            )

    async def confirm(self, claim: Claim, event: UUID | None) -> None:
        async with self.database.transaction() as db:
            student, stage, _ = await self._current(db, claim)
            if event is not None:
                changed = await db.execute(
                    """UPDATE agent.text_turns SET goal_outcome='confirmed'
                       WHERE student_id=%s AND id=%s AND goal_category IS NOT NULL""",
                    (student, event),
                )
                if changed.rowcount != 1:
                    raise RuntimeError("Goal event does not belong to this student")
            if event is None and stage == Stage.GOAL_KNOWN:
                # Earlier builds could attribute an existing goal to a /start.
                await db.execute(
                    """UPDATE agent.conversations c SET goal_event=NULL
                       WHERE student_id=%s AND goal_event IS NOT NULL AND NOT EXISTS (
                           SELECT 1 FROM agent.text_turns t WHERE t.id=c.goal_event
                           AND t.student_id=c.student_id AND t.goal_category IS NOT NULL
                       )""",
                    (student,),
                )
                return
            await db.execute(
                """UPDATE agent.conversations SET onboarding_version=1, goal_event=%s
                   WHERE student_id=%s""",
                (event, student),
            )
