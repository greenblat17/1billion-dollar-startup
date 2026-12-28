-- +goose Up
CREATE TABLE core.telegram_responses (
    turn_id bigint PRIMARY KEY REFERENCES core.telegram_turns(id),
    job_id bigint UNIQUE,
    lookup boolean NOT NULL DEFAULT false,
    attempts integer NOT NULL DEFAULT 0,
    agent_turn_id text UNIQUE,
    failure text,
    CHECK (agent_turn_id IS NULL OR failure IS NULL)
);

INSERT INTO core.telegram_responses (turn_id)
SELECT id FROM core.telegram_turns WHERE payload IS NOT NULL;

CREATE TABLE core.telegram_deliveries (
    delivery_id text PRIMARY KEY DEFAULT gen_random_uuid()::text,
    turn_id bigint NOT NULL REFERENCES core.telegram_responses(turn_id),
    position_index integer NOT NULL,
    message_id text UNIQUE,
    body text NOT NULL,
    workflow_id text NOT NULL,
    job_id bigint UNIQUE,
    reserved_until timestamptz,
    outcome text CHECK (outcome IN ('accepted','failed','unknown')),
    external_id text NOT NULL DEFAULT '',
    receipt_attempts integer NOT NULL DEFAULT 0,
    receipt_status text CHECK (receipt_status IN ('confirmed','failed','cancelled')),
    UNIQUE (turn_id, position_index),
    CONSTRAINT telegram_message_origin CHECK (
        message_id <> '' AND message_id IS NOT NULL
        OR (message_id IS NULL AND workflow_id = '' AND receipt_attempts = 0
            AND (receipt_status IS NULL OR receipt_status = 'cancelled'))
    ),
    CHECK (outcome IS NULL OR reserved_until IS NOT NULL),
    CHECK ((outcome IS NOT DISTINCT FROM 'accepted') = (external_id <> '')),
    CHECK (receipt_status IS NULL OR receipt_status = 'cancelled' OR outcome IS NOT NULL)
);
CREATE INDEX telegram_pending_response ON core.telegram_responses(turn_id)
WHERE agent_turn_id IS NULL AND failure IS NULL;
CREATE INDEX telegram_pending_receipt ON core.telegram_deliveries(turn_id)
WHERE receipt_status IS NULL;

-- +goose Down
DROP TABLE core.telegram_deliveries;
DROP TABLE core.telegram_responses;
