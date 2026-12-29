"""Keep profile commands and onboarding question events with their turn."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.text_turns
            ADD COLUMN profile_call_id text,
            ADD COLUMN profile_arguments text,
            ADD COLUMN profile_operation_id uuid UNIQUE,
            ADD COLUMN profile_changes jsonb,
            ADD COLUMN profile_outcome text
                CHECK (profile_outcome IN ('prepared', 'pending', 'confirmed', 'absent')),
            ADD COLUMN question_outcomes jsonb NOT NULL DEFAULT '{}',
            ADD COLUMN asked_topics text[] NOT NULL DEFAULT '{}',
            ADD CHECK ((profile_operation_id IS NULL) = (profile_changes IS NULL)),
            ADD CHECK ((profile_operation_id IS NULL) = (profile_outcome IS NULL)),
            ADD CHECK ((profile_call_id IS NULL) = (profile_arguments IS NULL))
    """)


def downgrade() -> None:
    raise NotImplementedError("Removing profile commands would lose recovery state")
