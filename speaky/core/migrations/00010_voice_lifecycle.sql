-- +goose Up
ALTER TABLE core.lesson_joins ADD COLUMN requested_at timestamptz NOT NULL DEFAULT clock_timestamp();

ALTER TABLE core.lessons
    ADD COLUMN startup_deadline timestamptz,
    ADD COLUMN voice_command text CHECK (voice_command IN ('reset','permit_start','permit_resume','user_end','close_room')),
    ADD COLUMN command_id text,
    ADD COLUMN ended_at timestamptz,
    ADD COLUMN duration_seconds bigint CHECK (duration_seconds >= 0),
    ADD COLUMN result_id text UNIQUE,
    ADD COLUMN voice_result jsonb,
    ADD CONSTRAINT voice_delivery CHECK ((voice_command IS NULL) = (command_id IS NULL)),
    ADD CONSTRAINT voice_completion CHECK ((ended_at IS NULL) = (duration_seconds IS NULL));

CREATE TABLE core.voice_operations (
    lesson_id text NOT NULL REFERENCES core.lessons(id),
    source text NOT NULL,
    operation_id text NOT NULL,
    voice_session_id text NOT NULL,
    connection_epoch bigint NOT NULL,
    value text NOT NULL,
    PRIMARY KEY (lesson_id, source, operation_id)
);

-- +goose Down
DROP TABLE core.voice_operations;
ALTER TABLE core.lessons DROP COLUMN startup_deadline, DROP COLUMN voice_command,
    DROP COLUMN command_id, DROP COLUMN ended_at, DROP COLUMN duration_seconds,
    DROP COLUMN result_id, DROP COLUMN voice_result;
ALTER TABLE core.lesson_joins DROP COLUMN requested_at;
