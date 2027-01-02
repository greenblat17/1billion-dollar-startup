-- +goose Up
ALTER TABLE core.lessons
    ADD COLUMN revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    ADD COLUMN voice_session_id text UNIQUE,
    ADD COLUMN connection_epoch bigint NOT NULL DEFAULT 0 CHECK (connection_epoch >= 0),
    ADD COLUMN conversation_id text,
    ADD COLUMN workflow_instance_id text,
    ADD COLUMN room_name text,
    ADD COLUMN participant_identity text,
    ADD COLUMN dispatch_id text,
    ADD COLUMN join_request_id text,
    ADD COLUMN client_ready boolean NOT NULL DEFAULT false,
    ADD COLUMN agent_ready boolean NOT NULL DEFAULT false,
    ADD COLUMN recovery_deadline timestamptz,
    ADD COLUMN stop_intent_id text,
    ADD COLUMN stop_accepted_at timestamptz,
    ADD CONSTRAINT voice_reservation CHECK (
        (voice_session_id IS NULL AND connection_epoch = 0 AND dispatch_id IS NULL)
        OR (voice_session_id IS NOT NULL AND connection_epoch > 0 AND conversation_id IS NOT NULL
            AND workflow_instance_id IS NOT NULL AND room_name IS NOT NULL
            AND room_name = 'speaky_' || voice_session_id AND participant_identity IS NOT NULL)
    ),
    ADD CONSTRAINT voice_stop CHECK ((stop_intent_id IS NULL) = (stop_accepted_at IS NULL));

CREATE TABLE core.lesson_joins (
    lesson_id text NOT NULL REFERENCES core.lessons(id),
    idempotency_key text NOT NULL,
    request_id text NOT NULL UNIQUE DEFAULT gen_random_uuid()::text,
    intent text NOT NULL CHECK (intent IN ('join', 'resume')),
    connection_epoch bigint NOT NULL CHECK (connection_epoch > 0),
    PRIMARY KEY (lesson_id, idempotency_key)
);

CREATE TABLE core.lesson_logins (
    lesson_id text NOT NULL REFERENCES core.lessons(id),
    student_id text NOT NULL REFERENCES core.students(id),
    fingerprint bytea NOT NULL,
    PRIMARY KEY (lesson_id, student_id, fingerprint)
);

-- +goose Down
DROP TABLE core.lesson_logins;
DROP TABLE core.lesson_joins;
ALTER TABLE core.lessons
    DROP COLUMN revision, DROP COLUMN voice_session_id, DROP COLUMN connection_epoch,
    DROP COLUMN conversation_id, DROP COLUMN workflow_instance_id, DROP COLUMN room_name,
    DROP COLUMN participant_identity, DROP COLUMN dispatch_id, DROP COLUMN join_request_id, DROP COLUMN client_ready,
    DROP COLUMN agent_ready, DROP COLUMN recovery_deadline, DROP COLUMN stop_intent_id,
    DROP COLUMN stop_accepted_at;
