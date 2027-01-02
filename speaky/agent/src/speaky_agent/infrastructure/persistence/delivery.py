from dataclasses import dataclass

import psycopg

from speaky_agent.domain.delivery import Receipt
from speaky_agent.domain.turn import TurnError

from .database import Database


@dataclass(frozen=True)
class PostgresDeliveries:
    database: Database

    async def record(self, receipt: Receipt) -> Receipt | TurnError:
        try:
            async with self.database.transaction() as db:
                return await self._record(db, receipt)
        except psycopg.errors.UniqueViolation as exc:
            if exc.diag.constraint_name == "unique_delivery_id":
                return TurnError.CONFLICT
            raise

    async def _record(
        self, db: psycopg.AsyncConnection, receipt: Receipt
    ) -> Receipt | TurnError:
        cursor = await db.execute(
            """SELECT t.student_id, t.request_id, t.id::text, m.workflow_instance_id,
                      m.delivery_id, m.delivery_status, m.external_message_id, m.unknown_at IS NOT NULL
               FROM agent.messages m JOIN agent.text_turns t ON t.id=m.turn_id
               WHERE m.role='assistant' AND m.message_id=%s AND t.status='completed'
               FOR UPDATE OF m""",
            (receipt.message_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return TurnError.MISSING
        if row[:4] != (
            receipt.student_id,
            receipt.request_id,
            receipt.turn_id,
            receipt.workflow_instance_id,
        ):
            return TurnError.FORBIDDEN
        action = receipt.transition(
            delivery_id=row[4], status=row[5], external_id=row[6], saw_unknown=row[7]
        )
        if action == "conflict":
            return TurnError.CONFLICT
        if action == "record":
            await db.execute(
                """UPDATE agent.messages
                   SET delivery_id=%s, delivery_status=%s, external_message_id=%s,
                       unknown_at=CASE WHEN %s THEN clock_timestamp() ELSE unknown_at END,
                       workflow_completed_at=CASE WHEN workflow_instance_id IS NOT NULL AND %s
                                                  THEN clock_timestamp() END
                   WHERE role='assistant' AND message_id=%s""",
                (
                    receipt.delivery_id,
                    receipt.outcome,
                    receipt.external_message_id,
                    receipt.outcome == "unknown",
                    receipt.outcome == "accepted",
                    receipt.message_id,
                ),
            )
        return receipt
