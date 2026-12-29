-- name: CreateIfAbsent :exec
INSERT INTO core.students (telegram_user_id) VALUES ($1)
ON CONFLICT (telegram_user_id) DO NOTHING;

-- name: FindStudent :one
SELECT id FROM core.students
WHERE telegram_user_id = $1 AND deletion_requested_at IS NULL;

-- name: ReadContext :one
SELECT s.id, s.current_cefr, g.id AS goal_id, g.category_id, g.original_text,
       s.self_reported_cefr, s.self_reported_skills, s.experience, s.preferred_address,
       s.desired_result, s.deadline, s.availability
FROM core.students AS s
LEFT JOIN core.learning_goals AS g ON g.student_id = s.id AND g.active
WHERE s.id = $1 AND s.deletion_requested_at IS NULL;

-- name: LockStudentForTurn :one
SELECT (deletion_requested_at IS NULL)::boolean AS active
FROM core.students WHERE id = $1 FOR SHARE;

-- name: LockExecution :one
SELECT execution_id, execution_epoch, lease_expires_at FROM core.students
WHERE id = $1 AND deletion_requested_at IS NULL FOR UPDATE;

-- name: SetExecution :exec
UPDATE core.students SET execution_id = $2, execution_epoch = $3, lease_expires_at = $4
WHERE id = $1;

-- name: RecordExecution :execrows
INSERT INTO core.execution_operations (operation_id, student_id, action, execution_id, execution_epoch, lease_expires_at)
VALUES ($1, $2, $3, $4, $5, $6)
ON CONFLICT (operation_id) DO NOTHING;

-- name: ReadExecutionOperation :one
SELECT * FROM core.execution_operations WHERE operation_id = $1;

-- name: UpsertGoal :one
INSERT INTO core.learning_goals (student_id, category_id, original_text)
VALUES ($1, $2, $3)
ON CONFLICT (student_id) WHERE active DO UPDATE
SET category_id = EXCLUDED.category_id, original_text = EXCLUDED.original_text
RETURNING id;

-- name: RecordGoal :execrows
INSERT INTO core.goal_operations (operation_id, student_id, goal_id, category_id, original_text)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT (operation_id) DO NOTHING;

-- name: ReadGoalOperation :one
SELECT o.* FROM core.goal_operations o JOIN core.students s ON s.id = o.student_id
WHERE operation_id = $1 AND s.deletion_requested_at IS NULL;

-- name: UpdateProfile :exec
UPDATE core.students SET
    self_reported_cefr = CASE WHEN sqlc.arg(has_cefr)::boolean THEN sqlc.narg(cefr)::text ELSE self_reported_cefr END,
    self_reported_skills = COALESCE(sqlc.narg(skills)::jsonb, self_reported_skills),
    experience = COALESCE(sqlc.narg(experience)::text, experience),
    preferred_address = COALESCE(sqlc.narg(preferred_address)::text, preferred_address),
    desired_result = COALESCE(sqlc.narg(desired_result)::text, desired_result),
    deadline = COALESCE(sqlc.narg(deadline)::text, deadline),
    availability = COALESCE(sqlc.narg(availability)::text, availability)
WHERE id = sqlc.arg(student_id);

-- name: RecordProfile :execrows
INSERT INTO core.profile_operations (operation_id, student_id, changes, profile)
VALUES ($1, $2, $3, $4)
ON CONFLICT (operation_id) DO NOTHING;

-- name: ReadProfileOperation :one
SELECT o.* FROM core.profile_operations o JOIN core.students s ON s.id = o.student_id
WHERE operation_id = $1 AND s.deletion_requested_at IS NULL;
