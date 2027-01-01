"""Keep the single profile retry budget across Agent restarts."""

from alembic import op

revision = "0009_profile_retry"
down_revision = "0008"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.text_turns
            ADD COLUMN profile_retry_started boolean NOT NULL DEFAULT false
    """)


def downgrade() -> None:
    raise NotImplementedError("Removing retry state could replay a spent profile retry")
