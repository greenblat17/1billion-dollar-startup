-- name: ReadTrialOperation :one
SELECT l.student_id, o.lesson_id, o.starts_at, o.timezone, o.duration_minutes
FROM core.trial_operations o
JOIN core.lessons l ON l.id = o.lesson_id
JOIN core.students s ON s.id = l.student_id
WHERE o.operation_id = $1 AND s.deletion_requested_at IS NULL;

-- name: ReadCurrentTrial :one
SELECT l.id, l.starts_at, l.timezone, l.duration_minutes, l.status
FROM core.lessons l JOIN core.students s ON s.id = l.student_id
WHERE l.student_id = $1 AND s.deletion_requested_at IS NULL
  AND l.lesson_type = 'trial' AND l.status IN ('scheduled', 'in_progress');

-- name: TrialConflicts :one
SELECT
    EXISTS (SELECT 1 FROM core.lessons l
            WHERE l.student_id = $1 AND lesson_type = 'trial' AND started_at IS NOT NULL) AS used,
    EXISTS (SELECT 1 FROM core.lessons l
            WHERE l.student_id = $1 AND status IN ('scheduled', 'in_progress')
              AND (lesson_type = 'trial' OR
                   (starts_at < sqlc.arg(starts_at)::timestamptz + sqlc.arg(duration_minutes)::integer * interval '1 minute'
                    AND starts_at + duration_minutes * interval '1 minute' > sqlc.arg(starts_at)))) AS booked;

-- name: CreateTrial :one
INSERT INTO core.lessons (student_id, lesson_type, status, starts_at, timezone, duration_minutes)
VALUES ($1, 'trial', 'scheduled', $2, $3, $4)
ON CONFLICT DO NOTHING
RETURNING id;

-- name: RecordTrial :execrows
INSERT INTO core.trial_operations (operation_id, lesson_id, starts_at, timezone, duration_minutes)
SELECT $1, id, starts_at, timezone, duration_minutes FROM core.lessons WHERE id = $2
ON CONFLICT (operation_id) DO NOTHING;
