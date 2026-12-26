-- +goose Up
CREATE TABLE core.students (
    id text PRIMARY KEY DEFAULT gen_random_uuid()::text CHECK (id <> ''),
    telegram_user_id bigint NOT NULL UNIQUE CHECK (telegram_user_id > 0),
    current_cefr text CHECK (current_cefr IN ('A1', 'A2', 'B1', 'B2', 'C1')),
    deletion_requested_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE core.learning_goals (
    id text PRIMARY KEY DEFAULT gen_random_uuid()::text CHECK (id <> ''),
    student_id text NOT NULL REFERENCES core.students (id),
    category_id text NOT NULL CHECK (category_id <> ''),
    original_text text NOT NULL CHECK (original_text <> ''),
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX learning_goals_one_active_per_student
    ON core.learning_goals (student_id) WHERE active;

-- +goose Down
DROP TABLE core.learning_goals;
DROP TABLE core.students;
