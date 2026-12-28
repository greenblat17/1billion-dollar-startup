"""Persist onboarding state and goal tool outcomes."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.conversations
            ADD COLUMN IF NOT EXISTS onboarding_version smallint NOT NULL DEFAULT 0
                CHECK (onboarding_version IN (0, 1)),
            ADD COLUMN IF NOT EXISTS goal_event uuid,
            ADD COLUMN IF NOT EXISTS execution_epoch bigint NOT NULL DEFAULT 0
    """)
    op.execute("""
        ALTER TABLE agent.text_turns
            ADD COLUMN IF NOT EXISTS goal_category text,
            ADD COLUMN IF NOT EXISTS goal_text text
    """)
    op.execute("""
        ALTER TABLE agent.text_turns
            ADD COLUMN IF NOT EXISTS goal_call_id text,
            ADD COLUMN IF NOT EXISTS goal_outcome text
                CHECK (goal_outcome IN ('prepared', 'pending', 'confirmed', 'absent'))
    """)


def downgrade() -> None:
    raise NotImplementedError("This revision may include pre-Alembic data")
