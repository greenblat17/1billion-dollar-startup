-- +goose Up
CREATE TABLE core.telegram_turns (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id text NOT NULL UNIQUE DEFAULT gen_random_uuid()::text,
    student_id text NOT NULL REFERENCES core.students(id),
    kind text NOT NULL CHECK (kind IN ('start', 'batch')),
    opened_at timestamptz NOT NULL,
    due_at timestamptz NOT NULL,
    job_id bigint UNIQUE,
    payload jsonb,
    failure text,
    CHECK (payload IS NULL OR failure IS NULL)
);

CREATE INDEX telegram_turns_student_order ON core.telegram_turns(student_id, id DESC);
CREATE INDEX telegram_pending ON core.telegram_turns(id)
    WHERE payload IS NULL AND failure IS NULL;

CREATE TABLE core.telegram_updates (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    bot_id bigint NOT NULL,
    update_id bigint NOT NULL,
    chat_id bigint NOT NULL,
    message_id bigint NOT NULL,
    body text NOT NULL,
    received_at timestamptz NOT NULL,
    turn_id bigint REFERENCES core.telegram_turns(id),
    UNIQUE (bot_id, update_id)
);

CREATE INDEX telegram_updates_turn ON core.telegram_updates(turn_id, seq);

-- +goose Down
DROP TABLE core.telegram_updates;
DROP TABLE core.telegram_turns;
