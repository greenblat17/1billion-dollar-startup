from dataclasses import dataclass
from uuid import UUID

import psycopg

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

    async def prepare(self, claim: Claim, write: GoalWrite) -> Execution:
        async with self.database.transaction() as db:
            student, stage, execution = await self._current(db, claim)
            if (
                stage != Stage.ASK_GOAL
                or student != write.student
                or claim.turn_id != write.operation_id
            ):
                raise RuntimeError("Stale goal write")
            # One goal command per turn. Its ID is the durable turn UUID.
            saved = await db.execute(
                """UPDATE agent.text_turns SET goal_category=%s, goal_text=%s
                   WHERE id=%s AND goal_category IS NULL""",
                (write.category, write.text, claim.turn_id),
            )
            if saved.rowcount != 1:
                raise RuntimeError("Goal command already prepared")
            await db.execute(
                "UPDATE agent.conversations SET execution_epoch=execution_epoch+1 WHERE student_id=%s",
                (student,),
            )
            return Execution(claim.turn_id, execution.epoch + 1, execution.expires_at)

    async def renew(self, claim: Claim) -> Execution:
        async with self.database.transaction() as db:
            _, stage, execution = await self._current(db, claim)
            if stage != Stage.ASK_GOAL:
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

    async def confirm(self, claim: Claim, event: UUID) -> None:
        async with self.database.transaction() as db:
            student, stage, _ = await self._current(db, claim)
            if stage == Stage.ASK_GOAL:
                await db.execute(
                    """UPDATE agent.conversations SET onboarding_version=1, goal_event=%s
                       WHERE student_id=%s AND onboarding_version=0""",
                    (event, student),
                )
