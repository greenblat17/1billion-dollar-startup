from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256

import psycopg
from psycopg.types.json import Jsonb

from speaky_agent.domain.ids import RequestID, StudentID
from speaky_agent.domain.turn import (
    Claim,
    Completed,
    Result,
    Turn,
    TurnError,
    claim_turn,
    replay_decision,
)

from .database import Database
from .turn_mapper import completed_turn, stored_input


@dataclass(frozen=True)
class PostgresTurnRepository:
    database: Database
    lease: float
    now: Callable[[], datetime] | None = None

    async def _read(
        self,
        db: psycopg.AsyncConnection,
        student_id: StudentID,
        request_id: RequestID,
        turn: Turn | None = None,
    ) -> Result:
        cursor = await db.execute(
            "SELECT student_id, input, id, status FROM agent.text_turns WHERE request_id=%s",
            (request_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return TurnError.MISSING
        student, original, turn_id, status = row
        decision = replay_decision(
            owner=StudentID(student),
            student=student_id,
            matches_input=turn is None or original == stored_input(turn.input),
            status=status,
        )
        if decision is not None:
            return decision
        cursor = await db.execute(
            """SELECT message_id, body, workflow_instance_id FROM agent.messages
               WHERE turn_id=%s AND role='assistant' ORDER BY sequence_no""",
            (turn_id,),
        )
        messages = await cursor.fetchall()
        lesson_id = None
        if any(workflow for _, _, workflow in messages):
            cursor = await db.execute(
                """SELECT t.trial_lesson_id FROM agent.text_turns t
                   JOIN agent.conversations c USING (student_id)
                   JOIN agent.messages m ON m.workflow_instance_id=c.onboarding_id::text
                   WHERE m.turn_id=%s AND t.student_id=%s AND t.trial_outcome='confirmed'""",
                (turn_id, student_id),
            )
            if booking := await cursor.fetchone():
                lesson_id = booking[0]
        return completed_turn(turn_id, messages, lesson_id)

    async def lookup(self, student_id: StudentID, request_id: RequestID) -> Result:
        async with self.database.transaction() as db:
            return await self._read(db, student_id, request_id)

    async def admit(self, turn: Turn) -> Claim | Result:
        received_at = self.now() if self.now else datetime.now(UTC)
        async with self.database.transaction() as db:
            await db.execute(
                "SELECT pg_advisory_xact_lock(1, hashtext(%s))", (turn.request_id,)
            )
            previous = await self._read(db, turn.student_id, turn.request_id, turn)
            if previous != TurnError.MISSING:
                return previous
            student = (turn.student_id,)
            await db.execute(
                "INSERT INTO agent.conversations VALUES (%s) ON CONFLICT DO NOTHING",
                student,
            )
            await db.execute(
                "SELECT 1 FROM agent.conversations WHERE student_id=%s FOR UPDATE",
                student,
            )
            busy = await db.execute(
                "SELECT 1 FROM agent.text_turns WHERE student_id=%s AND status='running'",
                student,
            )
            claim = claim_turn(
                busy=await busy.fetchone() is not None, received_at=received_at
            )
            if isinstance(claim, TurnError):
                return claim
            await db.execute(
                """INSERT INTO agent.text_turns (id,request_id,student_id,input,status,owner,received_at,expires_at)
                   VALUES (%s,%s,%s,%s,'running',%s,%s,clock_timestamp()+%s*interval '1 second')""",
                (
                    claim.turn_id,
                    turn.request_id,
                    turn.student_id,
                    Jsonb(stored_input(turn.input)),
                    claim.owner,
                    claim.received_at,
                    self.lease,
                ),
            )
            for item in turn.messages:
                await db.execute(
                    """INSERT INTO agent.messages (turn_id,role,message_id,update_id,body)
                       VALUES (%s,'user',%s,%s,%s)""",
                    (
                        claim.turn_id,
                        item.message_id,
                        item.update_id,
                        item.text,
                    ),
                )
            return claim

    async def complete(self, claim: Claim, result: Completed) -> None:
        async with self.database.transaction() as db:
            for output in result.messages:
                proposal = output.proposal
                await db.execute(
                    """INSERT INTO agent.messages (turn_id,role,message_id,body,workflow_instance_id,
                          question_topic,question_digest,proposed_at,proposed_zone)
                       VALUES (%s,'assistant',%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        claim.turn_id,
                        output.message_id,
                        output.text,
                        output.workflow_instance_id,
                        "confirm_time" if proposal else None,
                        sha256(output.text.encode()).digest() if proposal else None,
                        proposal.starts_at if proposal else None,
                        proposal.timezone if proposal else None,
                    ),
                )
            updated = await db.execute(
                """UPDATE agent.text_turns SET status='completed',owner=NULL
                   WHERE id=%s AND owner=%s AND status='running' AND expires_at > clock_timestamp()""",
                (claim.turn_id, claim.owner),
            )
            if updated.rowcount != 1:
                raise RuntimeError("Turn ownership expired")

    async def fail(self, claim: Claim) -> None:
        async with self.database.transaction() as db:
            await db.execute(
                """UPDATE agent.text_turns SET status='failed',owner=NULL
                   WHERE id=%s AND owner=%s AND status='running'""",
                (claim.turn_id, claim.owner),
            )

    async def close_interrupted_turns(self) -> None:
        """Only during exclusive startup, before accepting requests."""
        async with self.database.transaction() as db:
            await db.execute("LOCK TABLE agent.text_turns IN SHARE ROW EXCLUSIVE MODE")
            await db.execute(
                "UPDATE agent.text_turns SET status='failed', owner=NULL WHERE status='running'"
            )
