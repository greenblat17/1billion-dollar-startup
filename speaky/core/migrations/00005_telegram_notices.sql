-- +goose Up
ALTER TABLE core.telegram_deliveries
    ALTER COLUMN message_id DROP NOT NULL,
    ADD CONSTRAINT telegram_message_origin CHECK (
        message_id <> '' AND message_id IS NOT NULL
        OR (message_id IS NULL AND workflow_id = '' AND receipt_attempts = 0
            AND (receipt_status IS NULL OR receipt_status = 'cancelled'))
    );

-- +goose Down
ALTER TABLE core.telegram_deliveries
    DROP CONSTRAINT telegram_message_origin,
    ALTER COLUMN message_id SET NOT NULL;
