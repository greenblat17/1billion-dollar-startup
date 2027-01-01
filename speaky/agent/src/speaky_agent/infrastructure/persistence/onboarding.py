from dataclasses import dataclass
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from speaky_agent.domain.history import ToolCall, ToolExchange
from speaky_agent.domain.ids import StudentID, WorkflowID
from speaky_agent.domain.onboarding import (
    Execution,
    GoalWrite,
    ProfileAnswer,
    ProfileWrite,
    Stage,
    Write,
)
from speaky_agent.domain.trial import Booking, Schedule, TrialWrite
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
        self,
        claim: Claim,
        goal: GoalWrite | None,
        answer: ProfileAnswer,
        exchange: ToolExchange,
        expected: Stage,
        *,
        register: bool,
    ) -> tuple[Execution, ProfileWrite | None]:
        async with self.database.transaction() as db:
            student, stage, execution = await self._current(db, claim)
            if stage != expected or (
                goal and (student != goal.student or claim.turn_id != goal.operation_id)
            ):
                raise RuntimeError("Stale goal write")
            profile = (
                ProfileWrite(StudentID(student), uuid4(), answer.changes)
                if answer.changes
                else None
            )
            saved = await db.execute(
                """UPDATE agent.text_turns SET goal_category=%s, goal_text=%s,
                       goal_call_id=%s, goal_outcome=%s,
                       profile_call_id=%s, profile_arguments=%s, trial_decision=%s,
                       question_outcomes=%s,
                       facts_tool_name=%s, facts_output_on_confirmation=%s,
                       profile_operation_id=%s, profile_changes=%s, profile_outcome=%s
                   WHERE id=%s AND goal_category IS NULL AND profile_call_id IS NULL""",
                (
                    goal.category if goal else None,
                    goal.text if goal else None,
                    exchange.call.call_id if goal else None,
                    "prepared" if goal else None,
                    exchange.call.call_id,
                    exchange.call.arguments,
                    answer.trial_decision,
                    Jsonb(answer.question_updates),
                    exchange.call.name,
                    exchange.output,
                    profile.operation_id if profile else None,
                    Jsonb(profile.changes) if profile else None,
                    "prepared" if profile else None,
                    claim.turn_id,
                ),
            )
            if saved.rowcount != 1:
                raise RuntimeError("Onboarding command already prepared")
            if register and (goal or profile):
                execution = await _advance_execution(db, student, execution)
            return execution, profile

    async def profile_execution(
        self, claim: Claim, write: ProfileWrite, *, register: bool
    ) -> tuple[Stage, Execution] | None:
        async with self.database.transaction() as db:
            student, stage, execution = await self._current(db, claim)
            rows = await db.execute(
                """SELECT profile_retry_started FROM agent.text_turns
                   WHERE student_id=%s AND profile_operation_id=%s AND profile_outcome='pending'""",
                (student, write.operation_id),
            )
            row = await rows.fetchone()
            if row is None:
                raise RuntimeError("Missing pending profile command")
            if row[0]:
                return None
            if register:
                execution = await _advance_execution(db, student, execution)
            return stage, execution

    async def begin_profile_retry(
        self, claim: Claim, expected: Stage, write: ProfileWrite, grant: Execution
    ) -> None:
        async with self.database.transaction() as db:
            student, stage, execution = await self._current(db, claim)
            if stage != expected or grant != execution or student != write.student:
                raise RuntimeError("Stale profile retry")
            # Consume the retry before sending, even if its response is lost.
            changed = await db.execute(
                """UPDATE agent.text_turns SET profile_retry_started=true
                   WHERE student_id=%s AND profile_operation_id=%s AND profile_changes=%s
                     AND profile_outcome='pending' AND NOT profile_retry_started""",
                (student, write.operation_id, Jsonb(write.changes)),
            )
            if changed.rowcount != 1:
                raise RuntimeError("Invalid pending profile retry")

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

    async def booking(self, claim: Claim) -> Booking | None:
        async with self.database.transaction() as db:
            student, _, _ = await self._current(db, claim)
            rows = await db.execute(
                """SELECT c.onboarding_id::text, t.trial_operation_id, t.trial_starts_at,
                          t.trial_timezone, t.trial_duration_minutes, t.trial_lesson_id,
                          m.message_id, m.workflow_completed_at
                   FROM agent.conversations c JOIN agent.text_turns t USING (student_id)
                   LEFT JOIN agent.messages m ON m.workflow_instance_id=c.onboarding_id::text
                   WHERE c.student_id=%s AND t.trial_outcome IN ('pending','confirmed')""",
                (student,),
            )
            row = await rows.fetchone()
            if row is None:
                return None
            workflow, operation, instant, zone, duration, lesson, final, completed = row
            return Booking(
                WorkflowID(workflow),
                TrialWrite(operation, Schedule(instant, zone, duration)),
                lesson,
                final,
                completed,
            )

    async def trial_execution(
        self, claim: Claim, write: TrialWrite, call: ToolCall, *, register: bool
    ) -> Execution:
        async with self.database.transaction() as db:
            student, stage, execution = await self._current(db, claim)
            if stage != Stage.GOAL_KNOWN:
                raise RuntimeError("Missing confirmed goal")
            if register:
                execution = await _advance_execution(db, student, execution)
            pending = await db.execute(
                """SELECT 1 FROM agent.text_turns
                   WHERE student_id=%s AND trial_operation_id=%s AND trial_outcome='pending'""",
                (student, write.operation_id),
            )
            if await pending.fetchone() is None:
                await db.execute(
                    """UPDATE agent.text_turns SET trial_operation_id=%s, trial_starts_at=%s,
                           trial_timezone=%s, trial_duration_minutes=%s, trial_outcome='pending'
                       WHERE id=%s""",
                    (
                        write.operation_id,
                        write.schedule.starts_at,
                        write.schedule.timezone,
                        write.schedule.duration_minutes,
                        claim.turn_id,
                    ),
                )
            # A retry after confirmed absence can reuse an operation in an older turn.
            await db.execute(
                """UPDATE agent.text_turns SET trial_call_turn_id=%s, trial_call_id=%s, trial_arguments=%s
                   WHERE student_id=%s AND trial_operation_id=%s AND trial_outcome='pending'""",
                (
                    claim.turn_id,
                    call.call_id,
                    call.arguments,
                    student,
                    write.operation_id,
                ),
            )
            return execution

    async def resolve_trial(
        self,
        claim: Claim,
        write: TrialWrite,
        lesson_id: str | None,
        *,
        rejection: str | None = None,
    ) -> None:
        async with self.database.transaction() as db:
            student, _, _ = await self._current(db, claim)
            changed = await db.execute(
                """UPDATE agent.text_turns SET trial_lesson_id=%s, trial_outcome=%s, trial_output=%s
                   WHERE student_id=%s AND trial_operation_id=%s AND trial_outcome='pending'""",
                (
                    lesson_id,
                    "confirmed" if lesson_id else "rejected",
                    rejection,
                    student,
                    write.operation_id,
                ),
            )
            if changed.rowcount != 1:
                raise RuntimeError("Missing pending trial")

    async def record_trial_output(
        self, claim: Claim, write: TrialWrite, output: str
    ) -> None:
        async with self.database.transaction() as db:
            student, _, _ = await self._current(db, claim)
            await db.execute(
                """UPDATE agent.text_turns SET trial_output=%s
                   WHERE student_id=%s AND trial_operation_id=%s AND trial_outcome='confirmed'
                     AND trial_call_id IS NOT NULL AND trial_output IS NULL""",
                (output, student, write.operation_id),
            )


async def _advance_execution(
    db: psycopg.AsyncConnection, student: str, current: Execution
) -> Execution:
    await db.execute(
        "UPDATE agent.conversations SET execution_epoch=execution_epoch+1 WHERE student_id=%s",
        (student,),
    )
    return Execution(current.turn_id, current.epoch + 1, current.expires_at)
