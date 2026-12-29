"""Preserve student decisions independently of Telegram delivery."""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.text_turns ADD COLUMN trial_decision text
            CHECK (trial_decision IN ('intro', 'consented', 'declined', 'stopped'))
    """)


def downgrade() -> None:
    raise NotImplementedError("Removing trial decisions would lose onboarding state")
