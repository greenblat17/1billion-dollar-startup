"""Preserve the Agent receipt time for relative dates in student messages."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.execute("ALTER TABLE agent.text_turns ADD COLUMN received_at timestamptz")


def downgrade() -> None:
    raise NotImplementedError("Removing receipt times would lose relative date context")
