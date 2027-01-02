"""Track the worker lease, ambiguous start and result delivery on the reservation."""

from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.voice_sessions
            ADD COLUMN lease_expires_at timestamptz,
            ADD COLUMN start_epoch bigint,
            ADD COLUMN result_delivered_at timestamptz;
        CREATE INDEX pending_voice_results ON agent.voice_sessions (id)
            WHERE result_delivered_at IS NULL
    """)


def downgrade() -> None:
    raise NotImplementedError("Removing recovery data would lose pending results")
