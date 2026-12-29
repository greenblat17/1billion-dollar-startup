"""Create Agent conversations, turns and messages."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS agent.conversations (
            student_id text PRIMARY KEY
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS agent.text_turns (
            id uuid PRIMARY KEY,
            request_id text UNIQUE NOT NULL,
            student_id text NOT NULL REFERENCES agent.conversations,
            input jsonb NOT NULL,
            status text NOT NULL CHECK (status IN ('running','completed','failed')),
            owner uuid UNIQUE,
            expires_at timestamptz NOT NULL,
            CHECK ((status = 'running') = (owner IS NOT NULL))
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS one_running_turn
            ON agent.text_turns (student_id) WHERE status = 'running'
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS agent.messages (
            sequence_no bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            turn_id uuid NOT NULL REFERENCES agent.text_turns,
            role text NOT NULL CHECK (role IN ('user','assistant')),
            message_id text NOT NULL,
            update_id text,
            body text NOT NULL CHECK (body <> ''),
            CHECK ((role = 'user') = (update_id IS NOT NULL))
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS messages_by_turn ON agent.messages (turn_id, sequence_no)
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS unique_output_id
            ON agent.messages (message_id) WHERE role = 'assistant'
    """)


def downgrade() -> None:
    raise NotImplementedError("This revision may include pre-Alembic data")
