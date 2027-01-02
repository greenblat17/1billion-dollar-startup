"""Keep committed voice items separate from Telegram turns and receipts."""

from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.voice_sessions
            ADD UNIQUE (id, conversation_id),
            ADD COLUMN workflow_stage text NOT NULL DEFAULT 'introduction'
                CHECK (workflow_stage IN ('introduction','conversation','feedback','next_steps','farewell','wrap_up')),
            ADD COLUMN transcript_to_sequence_no bigint NOT NULL DEFAULT 0
                CHECK (transcript_to_sequence_no >= 0),
            ADD COLUMN transcript_complete boolean NOT NULL DEFAULT false;
        ALTER TABLE agent.voice_sessions ALTER COLUMN workflow_stage DROP DEFAULT;
        CREATE INDEX voice_by_conversation ON agent.voice_sessions (conversation_id, student_id);
        CREATE TABLE agent.voice_messages (
            sequence_no bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            session_id uuid NOT NULL,
            conversation_id uuid NOT NULL,
            FOREIGN KEY (session_id, conversation_id) REFERENCES agent.voice_sessions (id, conversation_id),
            message_id text NOT NULL CHECK (message_id <> ''),
            UNIQUE (conversation_id, message_id),
            role text NOT NULL CHECK (role IN ('user','assistant')),
            workflow_stage text NOT NULL,
            body text NOT NULL,
            occurred_at timestamptz,
            interrupted boolean,
            playout text NOT NULL CHECK (playout IN ('unknown','partial','delivered')),
            stt text NOT NULL CHECK (stt IN ('unknown','partial','final')),
            fluency_evidence jsonb NOT NULL,
            CHECK ((role='user' AND playout='unknown') OR (role='assistant' AND stt='unknown'))
        );
        CREATE INDEX voice_history ON agent.voice_messages (conversation_id, sequence_no)
    """)


def downgrade() -> None:
    raise NotImplementedError("Removing history would lose voice transcripts")
