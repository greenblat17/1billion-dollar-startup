-- +goose Up
CREATE TABLE core.lessons (
    id text PRIMARY KEY DEFAULT gen_random_uuid()::text,
    student_id text NOT NULL REFERENCES core.students (id),
    lesson_type text NOT NULL CHECK (lesson_type IN ('trial', 'regular')),
    status text NOT NULL CHECK (status IN ('scheduled', 'in_progress', 'completed', 'cancelled', 'no_show', 'interrupted', 'ended_early')),
    starts_at timestamptz NOT NULL,
    timezone text NOT NULL CHECK (timezone <> ''),
    duration_minutes integer NOT NULL CHECK (duration_minutes > 0),
    started_at timestamptz,
    CHECK (status = 'interrupted' OR (started_at IS NOT NULL) = (status IN ('in_progress', 'completed', 'ended_early')))
);

-- Only an unstarted, terminal Trial frees the student to book again.
CREATE UNIQUE INDEX lessons_one_trial_per_student ON core.lessons (student_id)
    WHERE lesson_type = 'trial' AND (status = 'scheduled' OR started_at IS NOT NULL);

CREATE TABLE core.trial_operations (
    operation_id text PRIMARY KEY CHECK (operation_id <> ''),
    lesson_id text NOT NULL UNIQUE REFERENCES core.lessons (id),
    starts_at timestamptz NOT NULL,
    timezone text NOT NULL,
    duration_minutes integer NOT NULL
);

-- +goose Down
DROP TABLE core.trial_operations;
DROP TABLE core.lessons;
