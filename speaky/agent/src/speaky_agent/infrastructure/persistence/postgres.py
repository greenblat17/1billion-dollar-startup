import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from speaky_agent.domain.history import HistoryItem
from speaky_agent.domain.turn import (
    Batch,
    Claim,
    Completed,
    Message,
    Output,
    Result,
    Start,
    Turn,
    TurnError,
    TurnState,
)


def stored_input(incoming: Start | Batch) -> dict[str, object]:
    if isinstance(incoming, Start):
        return {
            "type": "start",
            "update_id": incoming.update_id,
            "message_id": incoming.message_id,
        }
    return {
        "type": "batch",
        "messages": [
            {
                "update_id": item.update_id,
                "message_id": item.message_id,
                "text": item.text,
            }
            for item in incoming.messages
        ],
    }


@dataclass(frozen=True)
class Postgres:
    dsn: str = field(repr=False)
    timeout: float
    lease: float

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[psycopg.AsyncConnection]:
        async with asyncio.timeout(self.timeout):
            async with await psycopg.AsyncConnection.connect(self.dsn) as db:
                yield db

    async def migrate(self) -> None:
        async with self.transaction() as db:
            await db.execute("SELECT pg_advisory_xact_lock(8799301)")
            await db.execute(Path(__file__).with_name("schema.sql").read_bytes())

    async def _read(
        self,
        db: psycopg.AsyncConnection,
        student_id: str,
        request_id: str,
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
        if student != student_id:
            return TurnError.FORBIDDEN
        if turn and original != stored_input(turn.input):
            return TurnError.CONFLICT
        if status != "completed":
            return TurnState.RUNNING if status == "running" else TurnState.FAILED
        cursor = await db.execute(
            """SELECT message_id, body FROM agent.messages
               WHERE turn_id=%s AND role='assistant' ORDER BY sequence_no""",
            (turn_id,),
        )
        rows = await cursor.fetchall()
        return Completed(
            turn_id=turn_id,
            messages=tuple(Output(message_id=i, text=t) for i, t in rows),
        )

    async def lookup(self, student_id: str, request_id: str) -> Result:
        async with self.transaction() as db:
            return await self._read(db, student_id, request_id)

    async def admit(self, turn: Turn) -> Claim | Result:
        async with self.transaction() as db:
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
            if await busy.fetchone():
                return TurnError.BUSY
            claim = Claim(uuid4(), uuid4())
            await db.execute(
                """INSERT INTO agent.text_turns (id,request_id,student_id,input,status,owner,expires_at)
                   VALUES (%s,%s,%s,%s,'running',%s,clock_timestamp()+%s*interval '1 second')""",
                (
                    claim.turn_id,
                    turn.request_id,
                    turn.student_id,
                    Jsonb(stored_input(turn.input)),
                    claim.owner,
                    self.lease,
                ),
            )
            incoming = turn.input
            for item in (
                incoming.messages if isinstance(incoming, Batch) else (incoming,)
            ):
                await db.execute(
                    """INSERT INTO agent.messages (turn_id,role,message_id,update_id,body)
                       VALUES (%s,'user',%s,%s,%s)""",
                    (
                        claim.turn_id,
                        item.message_id,
                        item.update_id,
                        item.text if isinstance(item, Message) else "/start",
                    ),
                )
            return claim

    async def history(self, student_id: str) -> list[HistoryItem]:
        async with self.transaction() as db:
            rows = await db.execute(
                """SELECT role, body FROM agent.messages m JOIN agent.text_turns t ON t.id=m.turn_id
                   WHERE t.student_id=%s AND t.status='completed' ORDER BY sequence_no""",
                (student_id,),
            )
            return [HistoryItem(role, text) for role, text in await rows.fetchall()]

    async def complete(self, claim: Claim, result: Completed) -> None:
        async with self.transaction() as db:
            for output in result.messages:
                await db.execute(
                    """INSERT INTO agent.messages (turn_id,role,message_id,body)
                       VALUES (%s,'assistant',%s,%s)""",
                    (claim.turn_id, output.message_id, output.text),
                )
            updated = await db.execute(
                """UPDATE agent.text_turns SET status='completed',owner=NULL
                   WHERE id=%s AND owner=%s AND status='running' AND expires_at > clock_timestamp()""",
                (claim.turn_id, claim.owner),
            )
            if updated.rowcount != 1:
                raise RuntimeError("Turn ownership expired")

    async def fail(self, claim: Claim) -> None:
        async with self.transaction() as db:
            await db.execute(
                """UPDATE agent.text_turns SET status='failed',owner=NULL
                   WHERE id=%s AND owner=%s AND status='running'""",
                (claim.turn_id, claim.owner),
            )

    async def close_interrupted_turns(self) -> None:
        """Only during exclusive startup, before accepting requests."""
        async with self.transaction() as db:
            # Wait out any final commit from the stopped process before taking a snapshot.
            await db.execute("LOCK TABLE agent.text_turns IN SHARE ROW EXCLUSIVE MODE")
            await db.execute(
                "UPDATE agent.text_turns SET status='failed', owner=NULL WHERE status='running'"
            )
