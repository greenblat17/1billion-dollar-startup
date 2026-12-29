"""Keep a recoverable scheduling command and its onboarding identity."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.conversations
            ADD COLUMN onboarding_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid()
    """)
    op.execute("""
        ALTER TABLE agent.text_turns
            ADD COLUMN trial_operation_id uuid UNIQUE,
            ADD COLUMN trial_starts_at timestamptz,
            ADD COLUMN trial_timezone text,
            ADD COLUMN trial_duration_minutes integer CHECK (trial_duration_minutes > 0),
            ADD COLUMN trial_outcome text CHECK (trial_outcome IN ('pending','confirmed','rejected')),
            ADD COLUMN trial_lesson_id text,
            ADD CHECK (num_nonnulls(trial_operation_id, trial_starts_at, trial_timezone,
                                   trial_duration_minutes, trial_outcome) IN (0,5)),
            ADD CHECK ((trial_lesson_id IS NOT NULL) = (trial_outcome IS NOT DISTINCT FROM 'confirmed'))
    """)
    op.execute("""
        CREATE UNIQUE INDEX one_onboarding_trial ON agent.text_turns(student_id)
            WHERE trial_outcome IN ('pending','confirmed')
    """)


def downgrade() -> None:
    raise NotImplementedError("Removing scheduling commands would lose trial state")
