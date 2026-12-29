-- +goose Up
ALTER TABLE core.students
    ADD COLUMN execution_id text,
    ADD COLUMN execution_epoch bigint,
    ADD COLUMN lease_expires_at timestamptz,
    ADD CONSTRAINT students_execution_tuple CHECK (
        num_nonnulls(execution_id, execution_epoch, lease_expires_at) IN (0, 3)
        AND execution_epoch > 0 AND execution_id <> ''
    );

CREATE TABLE core.goal_operations (
    operation_id text PRIMARY KEY CHECK (operation_id <> ''),
    student_id text NOT NULL REFERENCES core.students (id),
    goal_id text NOT NULL REFERENCES core.learning_goals (id),
    category_id text NOT NULL CHECK (category_id IN ('work','study','travel','relocation','exams','everyday','other')),
    original_text text NOT NULL CHECK (original_text <> '')
);

CREATE TABLE core.execution_operations (
    operation_id text PRIMARY KEY CHECK (operation_id <> ''),
    student_id text NOT NULL REFERENCES core.students (id),
    action text NOT NULL CHECK (action IN ('register','renew','release')),
    execution_id text NOT NULL CHECK (execution_id <> ''),
    execution_epoch bigint NOT NULL CHECK (execution_epoch > 0),
    lease_expires_at timestamptz NOT NULL
);

-- +goose Down
DROP TABLE core.execution_operations;
DROP TABLE core.goal_operations;
ALTER TABLE core.students DROP CONSTRAINT students_execution_tuple,
    DROP COLUMN execution_id, DROP COLUMN execution_epoch, DROP COLUMN lease_expires_at;
