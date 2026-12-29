"""Bind Telegram delivery and onboarding completion to the original reply."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.messages
            ADD COLUMN delivery_id text CONSTRAINT unique_delivery_id UNIQUE,
            ADD COLUMN delivery_status text CHECK (delivery_status IN ('accepted','failed','unknown')),
            ADD COLUMN external_message_id text,
            ADD COLUMN unknown_at timestamptz,
            ADD COLUMN workflow_instance_id text UNIQUE,
            ADD COLUMN workflow_completed_at timestamptz,
            ADD CHECK (role = 'assistant' OR (delivery_id IS NULL AND workflow_instance_id IS NULL)),
            ADD CHECK ((delivery_id IS NULL) = (delivery_status IS NULL)),
            ADD CHECK ((external_message_id IS NOT NULL) = (delivery_status IS NOT DISTINCT FROM 'accepted')),
            ADD CHECK (unknown_at IS NULL OR coalesce(delivery_status IN ('unknown','accepted'), false)),
            ADD CHECK ((workflow_completed_at IS NOT NULL) =
                       (workflow_instance_id IS NOT NULL AND external_message_id IS NOT NULL))
    """)
    op.execute("""
        CREATE UNIQUE INDEX one_final_message_per_turn
            ON agent.messages(turn_id) WHERE workflow_instance_id IS NOT NULL
    """)


def downgrade() -> None:
    raise NotImplementedError(
        "Removing receipts would lose delivery and onboarding state"
    )
