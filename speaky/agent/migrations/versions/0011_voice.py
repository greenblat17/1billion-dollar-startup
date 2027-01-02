"""One voice reservation per student, shared by API and RTC jobs."""

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE agent.voice_sessions (
            id uuid PRIMARY KEY,
            student_id text NOT NULL REFERENCES agent.conversations(student_id),
            lesson_id text NOT NULL,
            lesson_type text NOT NULL CHECK (lesson_type IN ('trial', 'regular')),
            conversation_id uuid NOT NULL,
            workflow_instance_id uuid NOT NULL,
            correlation_id text NOT NULL,
            connection_epoch bigint NOT NULL CHECK (connection_epoch > 0),
            startup_deadline timestamptz NOT NULL,
            execution_epoch bigint,
            agent_ready boolean NOT NULL DEFAULT false,
            permitted boolean NOT NULL DEFAULT false,
            started_at timestamptz,
            recovery_deadline timestamptz,
            elapsed_ms bigint NOT NULL DEFAULT 0 CHECK (elapsed_ms >= 0),
            as_of timestamptz,
            status text NOT NULL DEFAULT 'initializing'
                CHECK (status IN ('initializing','connecting','active','finalizing','completed','failed')),
            termination_reason text,
            CHECK (NOT permitted OR agent_ready),
            CHECK (status <> 'active' OR (permitted AND started_at IS NOT NULL AND as_of IS NOT NULL))
        );
        CREATE UNIQUE INDEX student_voice_admission ON agent.voice_sessions(student_id)
            WHERE status NOT IN ('completed','failed');
        CREATE TABLE agent.voice_operations (
            student_id text NOT NULL,
            kind text NOT NULL,
            operation_id text NOT NULL,
            session_id uuid NOT NULL REFERENCES agent.voice_sessions(id),
            payload jsonb NOT NULL,
            PRIMARY KEY (student_id, kind, operation_id)
        )
    """)


def downgrade() -> None:
    raise NotImplementedError("Removing reservations would lose voice ownership")
