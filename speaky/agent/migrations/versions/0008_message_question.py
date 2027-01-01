"""Store the subject of the delivered question with its precise message."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.messages
          ADD COLUMN question_topic text,
          ADD COLUMN question_digest bytea,
          ADD COLUMN proposed_at timestamptz,
          ADD COLUMN proposed_zone text,
          ADD CHECK (question_topic IS NULL OR role = 'assistant'),
          ADD CHECK ((question_topic IS NULL) = (question_digest IS NULL)),
          ADD CHECK ((proposed_at IS NULL) = (proposed_zone IS NULL)),
          ADD CHECK ((proposed_at IS NOT NULL) = (question_topic IS NOT DISTINCT FROM 'confirm_time'))
    """)


def downgrade() -> None:
    raise NotImplementedError("Removing questions would lose consent context")
