-- +goose Up
ALTER TABLE core.students
    ADD COLUMN self_reported_cefr text CHECK (self_reported_cefr IN ('from_scratch','A1','A2','B1','B2','C1','C2')),
    ADD COLUMN self_reported_skills jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(self_reported_skills) = 'array'),
    ADD COLUMN experience text CHECK (experience <> ''),
    ADD COLUMN preferred_address text CHECK (preferred_address <> ''),
    ADD COLUMN desired_result text CHECK (desired_result <> ''),
    ADD COLUMN deadline text CHECK (deadline <> ''),
    ADD COLUMN availability text CHECK (availability <> '');

CREATE TABLE core.profile_operations (
    operation_id text PRIMARY KEY CHECK (operation_id <> ''),
    student_id text NOT NULL REFERENCES core.students (id),
    changes jsonb NOT NULL,
    profile jsonb NOT NULL
);

-- +goose Down
DROP TABLE core.profile_operations;
ALTER TABLE core.students
    DROP COLUMN self_reported_cefr, DROP COLUMN self_reported_skills,
    DROP COLUMN experience, DROP COLUMN preferred_address,
    DROP COLUMN desired_result, DROP COLUMN deadline, DROP COLUMN availability;
