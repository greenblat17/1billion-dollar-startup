from dataclasses import dataclass
from uuid import UUID

import psycopg

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.onboarding import Execution, GoalWrite, Stage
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

    async def prepare(
        self, claim: Claim, write: GoalWrite, call_id: str, expected: Stage
    ) -> Execution:
        async with self.database.transaction() as db:
            student, stage, execution = await self._current(db, claim)
            if (
                stage != expected
                or student != write.student
                or claim.turn_id != write.operation_id
            ):
                raise RuntimeError("Stale goal write")
            # One goal command per turn. Its ID is the durable turn UUID.
            saved = await db.execute(
                """UPDATE agent.text_turns SET goal_category=%s, goal_text=%s,
                       goal_call_id=%s, goal_outcome='prepared'
                   WHERE id=%s AND goal_category IS NULL""",
                (write.category, write.text, call_id, claim.turn_id),
            )
            if saved.rowcount != 1:
                raise RuntimeError("Goal command already prepared")
            await db.execute(
                "UPDATE agent.conversations SET execution_epoch=execution_epoch+1 WHERE student_id=%s",
                (student,),
            )
            return Execution(claim.turn_id, execution.epoch + 1, execution.expires_at)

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

    async def begin_write(self, claim: Claim, expected: Stage) -> None:
        async with self.database.transaction() as db:
            _, stage, _ = await self._current(db, claim)
            if stage != expected:
                raise RuntimeError("Stale goal write")
            changed = await db.execute(
                """UPDATE agent.text_turns SET goal_outcome='pending'
                   WHERE id=%s AND goal_outcome='prepared'""",
                (claim.turn_id,),
            )
            if changed.rowcount != 1:
                raise RuntimeError("Missing prepared goal command")

    async def pending(self, claim: Claim) -> list[GoalWrite]:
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
            return [
                GoalWrite(StudentID(student), key, category, text)
                for key, category, text in await rows.fetchall()
            ]

    async def resolve(self, claim: Claim, event: UUID, confirmed: bool) -> None:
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
