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

-- name: LockVoiceAdmission :exec
SELECT pg_advisory_lock(hashtextextended('voice:' || sqlc.arg(student_id)::text, 0));

-- name: UnlockVoiceAdmission :one
SELECT pg_advisory_unlock(hashtextextended('voice:' || sqlc.arg(student_id)::text, 0))::boolean AS released;

-- name: ReadVoiceLesson :one
SELECT l.*,
    EXISTS (SELECT 1 FROM core.lessons other
            WHERE other.student_id = l.student_id AND other.id <> l.id
              AND (other.status = 'in_progress' OR (other.status = 'scheduled' AND other.voice_session_id IS NOT NULL))) AS busy,
    EXISTS (SELECT 1 FROM core.lesson_logins a
            WHERE a.lesson_id = l.id AND a.student_id = l.student_id AND a.fingerprint = $3) AS bound,
    EXISTS (SELECT 1 FROM core.lesson_joins j
            WHERE j.lesson_id = l.id AND j.request_id = l.join_request_id AND j.connection_epoch = l.connection_epoch) AS joined
FROM core.lessons l JOIN core.students s ON s.id = l.student_id
WHERE l.id = $1 AND l.student_id = $2 AND s.deletion_requested_at IS NULL;

-- name: ReadJoin :one
SELECT * FROM core.lesson_joins WHERE lesson_id = $1 AND idempotency_key = $2;

-- name: RecordJoin :one
INSERT INTO core.lesson_joins (lesson_id, idempotency_key, intent, connection_epoch)
VALUES ($1, $2, $3, $4) RETURNING request_id;

-- name: BindVoice :execrows
UPDATE core.lessons SET voice_session_id = $1, connection_epoch = $2, conversation_id = $3,
    workflow_instance_id = $4, room_name = $5, participant_identity = $6,
    startup_deadline = coalesce(startup_deadline, (SELECT requested_at + interval '30 seconds'
        FROM core.lesson_joins WHERE request_id = $10)),
    join_request_id = $10, client_ready = false, agent_ready = false, revision = revision + 1
WHERE id = $7 AND student_id = $8 AND revision = $9 AND stop_intent_id IS NULL
    AND status IN ('scheduled','in_progress');

-- name: ConfirmDispatch :execrows
UPDATE core.lessons SET dispatch_id = $1
WHERE id = $2 AND student_id = $3 AND connection_epoch = $4
    AND stop_intent_id IS NULL AND status IN ('scheduled','in_progress')
    AND (dispatch_id IS NULL OR dispatch_id = $1);

-- name: BindLogin :exec
INSERT INTO core.lesson_logins (lesson_id, student_id, fingerprint)
VALUES ($1, $2, $3) ON CONFLICT DO NOTHING;

-- name: LockLesson :one
SELECT id FROM core.lessons WHERE id = $1 AND student_id = $2 FOR UPDATE;

-- name: VoiceOperation :one
SELECT voice_session_id, connection_epoch, value FROM core.voice_operations
WHERE lesson_id = $1 AND source = $2 AND operation_id = $3;

-- name: RecordVoiceOperation :exec
INSERT INTO core.voice_operations (lesson_id, source, operation_id, voice_session_id, connection_epoch, value)
VALUES ($1,$2,$3,$4,$5,$6);

-- name: SaveVoiceState :exec
UPDATE core.lessons SET
    status = $2, started_at = $3, connection_epoch = $4, client_ready = $5, agent_ready = $6,
    recovery_deadline = $7, stop_intent_id = $8, stop_accepted_at = $9,
    voice_command = $10, command_id = $11, ended_at = $12, duration_seconds = $13,
    result_id = $14, voice_result = $15, revision = revision + 1
WHERE id = $1;

-- name: PendingCommands :many
SELECT id, student_id, voice_session_id, connection_epoch, room_name, voice_command, command_id, recovery_deadline
FROM core.lessons WHERE voice_command IS NOT NULL;

-- name: ConfirmCommand :exec
UPDATE core.lessons SET voice_command = NULL, command_id = NULL
WHERE id = $1 AND command_id = $2;
