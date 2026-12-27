-- name: CreateIfAbsent :exec
INSERT INTO core.students (telegram_user_id) VALUES ($1)
ON CONFLICT (telegram_user_id) DO NOTHING;

-- name: FindStudent :one
SELECT id FROM core.students
WHERE telegram_user_id = $1 AND deletion_requested_at IS NULL;

-- name: ReadContext :one
SELECT s.id, s.current_cefr, g.id AS goal_id, g.category_id, g.original_text
FROM core.students AS s
LEFT JOIN core.learning_goals AS g ON g.student_id = s.id AND g.active
WHERE s.id = $1 AND s.deletion_requested_at IS NULL;

-- name: LockStudentForTurn :one
SELECT (deletion_requested_at IS NULL)::boolean AS active
FROM core.students WHERE id = $1 FOR SHARE;
