CREATE TABLE IF NOT EXISTS agent.conversations (
    student_id text PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS agent.text_turns (
    id uuid PRIMARY KEY,
    request_id text UNIQUE NOT NULL,
    student_id text NOT NULL REFERENCES agent.conversations,
    input jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('running','completed','failed')),
    owner uuid UNIQUE,
    expires_at timestamptz NOT NULL,
    CHECK ((status = 'running') = (owner IS NOT NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS one_running_turn
    ON agent.text_turns (student_id) WHERE status = 'running';

CREATE TABLE IF NOT EXISTS agent.messages (
    sequence_no bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    turn_id uuid NOT NULL REFERENCES agent.text_turns,
    role text NOT NULL CHECK (role IN ('user','assistant')),
    message_id text NOT NULL,
    update_id text,
    body text NOT NULL CHECK (body <> ''),
    CHECK ((role = 'user') = (update_id IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS messages_by_turn ON agent.messages (turn_id, sequence_no);
CREATE UNIQUE INDEX IF NOT EXISTS unique_output_id
    ON agent.messages (message_id) WHERE role = 'assistant';

ALTER TABLE agent.conversations
    ADD COLUMN IF NOT EXISTS onboarding_version smallint NOT NULL DEFAULT 0
        CHECK (onboarding_version IN (0, 1)),
    ADD COLUMN IF NOT EXISTS goal_event uuid,
    ADD COLUMN IF NOT EXISTS execution_epoch bigint NOT NULL DEFAULT 0;

ALTER TABLE agent.text_turns
    ADD COLUMN IF NOT EXISTS goal_category text,
    ADD COLUMN IF NOT EXISTS goal_text text;

ALTER TABLE agent.text_turns
    ADD COLUMN IF NOT EXISTS goal_call_id text,
    ADD COLUMN IF NOT EXISTS goal_outcome text
        CHECK (goal_outcome IN ('prepared', 'pending', 'confirmed', 'absent'));
