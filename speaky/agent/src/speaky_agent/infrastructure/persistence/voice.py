from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import class_row, dict_row
from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from speaky_agent.domain.ids import StudentID
from speaky_agent.domain.voice import (
    Binding,
    Control,
    Prepare,
    Reservation,
    Session,
    Stop,
    TranscriptItem,
    VoiceConflict,
    VoiceHistory,
    VoiceJob,
    VoiceMessage,
    VoiceResult,
)

from .admission import lock_student
from .database import Database

PAGE_SIZE = 50
TRANSCRIPT_ITEM = TypeAdapter(TranscriptItem)
RESULTS = """SELECT id AS session_id,student_id AS student,correlation_id AS trace,
                    lesson_id,conversation_id,termination_reason,elapsed_ms/1000 AS duration_seconds,
                    CASE WHEN started_at IS NULL THEN 'before_start' ELSE workflow_stage END AS end_stage,
                    transcript_to_sequence_no, transcript_complete
             FROM agent.voice_sessions WHERE status IN ('completed','failed')"""


async def _session(
    db: psycopg.AsyncConnection, student: StudentID, session_id: UUID
) -> Session:
    async with db.cursor(row_factory=class_row(Session)) as cursor:
        await cursor.execute(
            """SELECT id AS voice_session_id, lesson_id, conversation_id, connection_epoch,
                      agent_ready, CASE WHEN expired THEN 'failed' ELSE status END AS status,
                      CASE WHEN expired THEN 'startup_failure' ELSE termination_reason END AS termination_reason,
                      elapsed_ms, CASE WHEN started_at IS NOT NULL AND status='connecting'
                                       THEN clock_timestamp() ELSE as_of END AS as_of, started_at,
                      permitted, recovery_deadline
               FROM (SELECT *, status='initializing' AND startup_deadline<=clock_timestamp() AS expired
                     FROM agent.voice_sessions WHERE student_id=%s AND id=%s FOR UPDATE) AS reservation""",
            (student, session_id),
        )
        state = await cursor.fetchone()
        if state is None:
            raise VoiceConflict("NOT_FOUND")
        return state


async def _operation(
    db: psycopg.AsyncConnection,
    student: StudentID,
    request: Prepare | Control | Stop,
    session_id: UUID | None = None,
) -> UUID | None:
    payload = asdict(request)
    if isinstance(request, Control) and request.recovery_deadline is not None:
        payload["recovery_deadline"] = request.recovery_deadline.isoformat()
    key = request.request_id if isinstance(request, Prepare) else request.operation_id
    identity = (student, type(request).__name__, key)
    row = await (
        await db.execute(
            """SELECT session_id, payload FROM agent.voice_operations
           WHERE student_id=%s AND kind=%s AND operation_id=%s""",
            identity,
        )
    ).fetchone()
    if row:
        if row[1] != payload or (session_id and session_id != row[0]):
            raise VoiceConflict("IDEMPOTENCY_CONFLICT")
        return row[0]
    if session_id:
        await db.execute(
            "INSERT INTO agent.voice_operations VALUES (%s,%s,%s,%s,%s)",
            (*identity, session_id, Jsonb(payload)),
        )
    return None


async def _reset(
    db: psycopg.AsyncConnection, session_id: UUID, epoch: int, deadline: datetime
) -> None:
    await db.execute(
        """UPDATE agent.voice_sessions SET connection_epoch=%s, agent_ready=false,
                  permitted=false, status='connecting', recovery_deadline=least(recovery_deadline,%s)
           WHERE id=%s""",
        (epoch, deadline, session_id),
    )


class PostgresVoice:
    def __init__(self, database: Database, startup_seconds: float):
        self.database = database
        self.startup = timedelta(seconds=startup_seconds)

    async def prepare(self, request: Prepare, trace: str) -> Reservation:
        student = request.student_id
        async with self.database.transaction() as db:
            await lock_student(db, student)
            session_id = await _operation(db, student, request)
            if session_id is None:
                session_id = await self._reserve(db, request, trace)
                await _operation(db, student, request, session_id)
            row = await (
                await db.execute(
                    "SELECT conversation_id,workflow_instance_id FROM agent.voice_sessions WHERE id=%s",
                    (session_id,),
                )
            ).fetchone()
            assert row is not None
            return Reservation(
                Binding(session_id, request.connection_epoch), row[0], row[1]
            )

    async def _reserve(
        self, db: psycopg.AsyncConnection, request: Prepare, trace: str
    ) -> UUID:
        row = await (
            await db.execute(
                """SELECT id,lesson_id,lesson_type,connection_epoch,recovery_deadline,status
               FROM agent.voice_sessions WHERE student_id=%s AND status NOT IN ('completed','failed') FOR UPDATE""",
                (request.student_id,),
            )
        ).fetchone()
        if row:
            current, lesson, kind, epoch, deadline, status = row
            if (
                request.intent != "resume"
                or lesson != request.lesson_id
                or kind != request.type
                or status != "connecting"
                or deadline is None
                or deadline <= datetime.now(UTC)
                or request.connection_epoch <= epoch
            ):
                raise VoiceConflict("SESSION_ALREADY_ACTIVE")
            await _reset(db, current, request.connection_epoch, deadline)
            return current
        if request.intent == "resume":
            raise VoiceConflict()
        await db.execute(
            "SELECT pg_advisory_xact_lock(2, hashtext(%s))", (request.lesson_id,)
        )
        previous = await (
            await db.execute(
                """SELECT conversation_id, workflow_instance_id, connection_epoch, student_id, lesson_type, started_at
               FROM agent.voice_sessions WHERE lesson_id=%s ORDER BY connection_epoch DESC LIMIT 1""",
                (request.lesson_id,),
            )
        ).fetchone()
        if previous and (
            previous[2] >= request.connection_epoch
            or previous[3] != request.student_id
            or previous[4] != request.type
            or previous[5] is not None
        ):
            raise VoiceConflict()
        session_id = uuid4()
        await db.execute(
            """INSERT INTO agent.voice_sessions(id,student_id,lesson_id,lesson_type,conversation_id,
                   workflow_instance_id,correlation_id,connection_epoch,startup_deadline,workflow_stage)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp()+%s,'conversation')""",
            (
                session_id,
                request.student_id,
                request.lesson_id,
                request.type,
                previous[0] if previous else uuid4(),
                previous[1] if previous else uuid4(),
                trace,
                request.connection_epoch,
                self.startup,
            ),
        )
        return session_id

    async def get(self, student: StudentID, session_id: UUID) -> Session:
        async with self.database.transaction() as db:
            return await _session(db, student, session_id)

    async def command(
        self, student: StudentID, session_id: UUID, command: Control | Stop
    ) -> None:
        async with self.database.transaction() as db:
            state = await _session(db, student, session_id)
            if state.lesson_id != command.lesson_id:
                raise VoiceConflict("NOT_FOUND")
            if await _operation(db, student, command, session_id):
                return
            if state.termination_reason:
                raise VoiceConflict("LESSON_ENDING")
            if isinstance(command, Stop):
                await db.execute(
                    """UPDATE agent.voice_sessions SET termination_reason=%s, agent_ready=false,
                           permitted=false,status=CASE WHEN execution_epoch IS NULL THEN 'completed' ELSE 'finalizing' END
                       WHERE id=%s""",
                    (command.reason, session_id),
                )
            elif command.recovery_deadline is not None:
                if (
                    command.connection_epoch < state.connection_epoch
                    or state.status == "initializing"
                ):
                    raise VoiceConflict()
                if command.connection_epoch > state.connection_epoch:
                    await _reset(
                        db,
                        session_id,
                        command.connection_epoch,
                        command.recovery_deadline,
                    )
            else:
                if state.recovery_deadline and state.recovery_deadline <= datetime.now(
                    UTC
                ):
                    raise VoiceConflict()
                if command.connection_epoch != state.connection_epoch:
                    raise VoiceConflict()
                if not state.agent_ready or (command.action == "permit_resume") != (
                    state.started_at is not None
                ):
                    raise VoiceConflict("NOT_READY")
                await db.execute(
                    """UPDATE agent.voice_sessions SET permitted=true,
                           start_epoch=CASE WHEN started_at IS NULL THEN connection_epoch ELSE start_epoch END
                       WHERE id=%s""",
                    (session_id,),
                )

    async def pending(self, binding: Binding) -> bool:
        async with self.database.transaction() as db:
            cursor = await db.execute(
                """SELECT 1 FROM agent.voice_sessions WHERE id=%s AND connection_epoch=%s
                     AND status='initializing' AND startup_deadline>clock_timestamp()""",
                (binding.voice_session_id, binding.connection_epoch),
            )
            return await cursor.fetchone() is not None

    async def claim(self, binding: Binding) -> VoiceJob | None:
        async with self.database.transaction() as db:
            row = await (
                await db.execute(
                    """SELECT student_id,lesson_id,conversation_id,correlation_id,startup_deadline,lesson_type
                   FROM agent.voice_sessions WHERE id=%s AND connection_epoch=%s
                     AND status='initializing' AND startup_deadline>clock_timestamp()""",
                    (binding.voice_session_id, binding.connection_epoch),
                )
            ).fetchone()
            if row is None:
                raise VoiceConflict()
            student, lesson, conversation, trace, deadline, kind = row
            await lock_student(db, student)
            busy = await db.execute(
                "SELECT 1 FROM agent.text_turns WHERE student_id=%s AND status='running'",
                (student,),
            )
            if await busy.fetchone():
                return None
            epoch = await (
                await db.execute(
                    """UPDATE agent.conversations SET execution_epoch=execution_epoch+1
                   WHERE student_id=%s RETURNING execution_epoch""",
                    (student,),
                )
            ).fetchone()
            assert epoch is not None
            claimed = await db.execute(
                """UPDATE agent.voice_sessions SET status='connecting',execution_epoch=%s,lease_expires_at=startup_deadline
                   WHERE id=%s AND status='initializing' AND startup_deadline>clock_timestamp()""",
                (epoch[0], binding.voice_session_id),
            )
            if claimed.rowcount != 1:
                raise VoiceConflict()
            return VoiceJob(
                binding, student, lesson, conversation, trace, epoch[0], deadline, kind
            )

    async def ready(self, job: VoiceJob, epoch: int, ready: bool) -> bool:
        async with self.database.transaction() as db:
            changed = await db.execute(
                """UPDATE agent.voice_sessions SET agent_ready=%s, permitted=false,status='connecting'
                   WHERE id=%s AND execution_epoch=%s AND connection_epoch=%s AND termination_reason IS NULL
                     AND lease_expires_at > clock_timestamp()""",
                (ready, job.binding.voice_session_id, job.execution_epoch, epoch),
            )
            return changed.rowcount == 1

    async def lease(self, job: VoiceJob, until: datetime) -> None:
        async with self.database.transaction() as db:
            changed = await db.execute(
                """UPDATE agent.voice_sessions SET lease_expires_at=%s
                   WHERE id=%s AND execution_epoch=%s AND termination_reason IS NULL
                     AND lease_expires_at > clock_timestamp()""",
                (until, job.binding.voice_session_id, job.execution_epoch),
            )
            if not changed.rowcount:
                raise VoiceConflict()

    async def acknowledge(self, job: VoiceJob, started_at: datetime) -> None:
        async with self.database.transaction() as db:
            await db.execute(
                """UPDATE agent.voice_sessions SET started_at=coalesce(started_at,%s)
                   WHERE id=%s AND execution_epoch=%s AND status NOT IN ('completed','failed')""",
                (started_at, job.binding.voice_session_id, job.execution_epoch),
            )

    async def activate(self, job: VoiceJob, epoch: int, started_at: datetime) -> bool:
        async with self.database.transaction() as db:
            changed = await db.execute(
                """UPDATE agent.voice_sessions SET status='active',started_at=coalesce(started_at,%s),
                          as_of=clock_timestamp(),recovery_deadline=NULL
                   WHERE id=%s AND execution_epoch=%s AND connection_epoch=%s AND permitted
                     AND lease_expires_at > clock_timestamp()
                     AND status='connecting' AND (recovery_deadline IS NULL OR recovery_deadline>clock_timestamp())""",
                (started_at, job.binding.voice_session_id, job.execution_epoch, epoch),
            )
            return changed.rowcount == 1

    async def checkpoint(self, job: VoiceJob, epoch: int, elapsed_ms: int) -> bool:
        async with self.database.transaction() as db:
            changed = await db.execute(
                """UPDATE agent.voice_sessions SET elapsed_ms=%s,as_of=clock_timestamp()
                   WHERE id=%s AND execution_epoch=%s AND connection_epoch=%s AND status='active'
                     AND lease_expires_at > clock_timestamp()""",
                (elapsed_ms, job.binding.voice_session_id, job.execution_epoch, epoch),
            )
            return changed.rowcount == 1

    async def append(self, job: VoiceJob, messages: tuple[VoiceMessage, ...]) -> None:
        async with self.database.transaction() as db:
            session_id = job.binding.voice_session_id
            row = await (
                await db.execute(
                    """SELECT workflow_stage FROM agent.voice_sessions
                   WHERE id=%s AND student_id=%s AND conversation_id=%s AND execution_epoch=%s
                     AND started_at IS NOT NULL AND lease_expires_at>clock_timestamp()
                     AND status IN ('active','connecting','finalizing') FOR UPDATE""",
                    (session_id, job.student, job.conversation_id, job.execution_epoch),
                )
            ).fetchone()
            if not row:
                raise VoiceConflict()
            for item in messages:
                values = (
                    session_id,
                    job.conversation_id,
                    item.message_id,
                    item.role,
                    row[0],
                    item.text,
                    item.occurred_at,
                    item.interrupted,
                    item.playout,
                    item.stt,
                    Jsonb(asdict(item.fluency_evidence)),
                )
                inserted = await db.execute(
                    """INSERT INTO agent.voice_messages
                       (session_id,conversation_id,message_id,role,workflow_stage,body,occurred_at,
                        interrupted,playout,stt,fluency_evidence)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (conversation_id,message_id) DO NOTHING""",
                    values,
                )
                if not inserted.rowcount:
                    same = await db.execute(
                        """SELECT 1 FROM agent.voice_messages
                           WHERE (session_id,conversation_id,message_id,role,workflow_stage,body,occurred_at,
                                  interrupted,playout,stt,fluency_evidence) IS NOT DISTINCT FROM
                                 (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        values,
                    )
                    if not await same.fetchone():
                        raise VoiceConflict("IDEMPOTENCY_CONFLICT")

    async def finish(
        self, job: VoiceJob, reason: str, *, flushed: bool = False
    ) -> None:
        async with self.database.transaction() as db:
            state = await _session(db, job.student, job.binding.voice_session_id)
            if state.status in ("completed", "failed"):
                return
            await db.execute(
                """UPDATE agent.voice_sessions SET agent_ready=false, permitted=false,
                   status=CASE WHEN termination_reason='user_end' THEN 'completed' ELSE 'failed' END,
                   termination_reason=coalesce(termination_reason,
                       CASE WHEN started_at IS NOT NULL AND %s='startup_failure' THEN 'worker_failure'
                            ELSE %s END),
                   transcript_to_sequence_no=history.cutoff,
                   transcript_complete=%s AND history.complete AND started_at IS NOT NULL
                   FROM (SELECT coalesce(max(sequence_no),0) AS cutoff,
                                coalesce(bool_and(CASE WHEN role='user' THEN stt='final'
                                     ELSE playout='delivered' AND interrupted IS FALSE END),false) AS complete
                         FROM agent.voice_messages WHERE conversation_id=%s) history
                   WHERE id=%s AND execution_epoch=%s AND conversation_id=%s""",
                (
                    reason,
                    reason,
                    flushed,
                    job.conversation_id,
                    job.binding.voice_session_id,
                    job.execution_epoch,
                    job.conversation_id,
                ),
            )

    async def history(
        self, student: StudentID, conversation_id: UUID, after: int, cutoff: int
    ) -> VoiceHistory:
        async with self.database.transaction() as db:
            row = await (
                await db.execute(
                    """SELECT transcript_complete FROM agent.voice_sessions
                   WHERE student_id=%s AND conversation_id=%s AND transcript_to_sequence_no=%s
                     AND status IN ('completed','failed')""",
                    (student, conversation_id, cutoff),
                )
            ).fetchone()
            if not row:
                raise VoiceConflict("NOT_FOUND")
            async with db.cursor(row_factory=dict_row) as cursor:
                await cursor.execute(
                    """SELECT message_id,role,body AS text,occurred_at,interrupted,playout,stt,
                              fluency_evidence,conversation_id,sequence_no,workflow_stage
                       FROM agent.voice_messages
                       WHERE conversation_id=%s AND sequence_no>%s AND sequence_no<=%s
                       ORDER BY sequence_no LIMIT %s""",
                    (conversation_id, after, cutoff, PAGE_SIZE + 1),
                )
                items = tuple(
                    TRANSCRIPT_ITEM.validate_python(record)
                    for record in await cursor.fetchall()
                )
            return VoiceHistory(
                conversation_id,
                cutoff,
                row[0],
                len(items) > PAGE_SIZE,
                items[:PAGE_SIZE],
            )

    async def unconfirmed_start(self, job: VoiceJob) -> int | None:
        async with self.database.transaction() as db:
            row = await (
                await db.execute(
                    """SELECT start_epoch FROM agent.voice_sessions
                   WHERE id=%s AND execution_epoch=%s AND started_at IS NULL""",
                    (job.binding.voice_session_id, job.execution_epoch),
                )
            ).fetchone()
            return row[0] if row else None

    async def expired(self) -> list[VoiceJob]:
        async with self.database.transaction() as db:
            await db.execute(
                """UPDATE agent.voice_sessions SET status='failed', termination_reason='startup_failure'
                   WHERE status='initializing' AND startup_deadline <= clock_timestamp()"""
            )
            rows = await db.execute(
                """SELECT id,connection_epoch,student_id,lesson_id,conversation_id,correlation_id,
                          execution_epoch,startup_deadline,lesson_type
                   FROM agent.voice_sessions
                   WHERE execution_epoch IS NOT NULL AND status NOT IN ('completed','failed')
                     AND coalesce(lease_expires_at,startup_deadline) <= clock_timestamp()"""
            )
            return [
                VoiceJob(Binding(sid, epoch), *fields)
                async for sid, epoch, *fields in rows
            ]

    async def result(self, student: StudentID, session_id: UUID) -> VoiceResult:
        async with self.database.transaction() as db:
            async with db.cursor(row_factory=class_row(VoiceResult)) as cursor:
                await cursor.execute(
                    RESULTS + " AND student_id=%s AND id=%s", (student, session_id)
                )
                result = await cursor.fetchone()
                if not result:
                    raise VoiceConflict("NOT_FOUND")
                return result

    async def pending_results(self) -> list[VoiceResult]:
        async with self.database.transaction() as db:
            async with db.cursor(row_factory=class_row(VoiceResult)) as cursor:
                await cursor.execute(RESULTS + " AND result_delivered_at IS NULL")
                return await cursor.fetchall()

    async def delivered(self, session_id: UUID) -> None:
        async with self.database.transaction() as db:
            await db.execute(
                """UPDATE agent.voice_sessions SET result_delivered_at=clock_timestamp()
                   WHERE id=%s AND result_delivered_at IS NULL""",
                (session_id,),
            )
