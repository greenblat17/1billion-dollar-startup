-- +goose Up
ALTER TABLE core.telegram_deliveries
    ADD COLUMN trial_lesson_id text,
    ADD CONSTRAINT telegram_trial_confirmation CHECK (
        trial_lesson_id IS NULL OR (workflow_id <> '' AND trial_lesson_id <> '')
    );

-- +goose Down
ALTER TABLE core.telegram_deliveries DROP COLUMN trial_lesson_id;
