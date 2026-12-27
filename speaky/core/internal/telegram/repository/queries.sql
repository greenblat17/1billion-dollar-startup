-- name: RecordReceipt :one
INSERT INTO core.telegram_updates (bot_id, update_id, chat_id, message_id, body, received_at)
VALUES ($1,$2,0,0,'',$3)
ON CONFLICT (bot_id,update_id) DO NOTHING RETURNING seq;

-- name: AttachUpdate :exec
UPDATE core.telegram_updates
SET turn_id = $1, chat_id = $2, message_id = $3, body = $4
WHERE seq = $5;

-- name: LockChat :exec
SELECT pg_advisory_xact_lock(sqlc.arg(chat_id)::bigint);

-- name: Latest :one
SELECT * FROM core.telegram_turns WHERE student_id = $1 ORDER BY id DESC LIMIT 1 FOR UPDATE;

-- name: Extend :exec
UPDATE core.telegram_turns SET due_at = $1 WHERE id = $2;

-- name: OpenTurn :one
INSERT INTO core.telegram_turns (student_id, kind, opened_at, due_at)
VALUES ($1,$2,$3,$4) RETURNING id;

-- name: AssignJob :exec
UPDATE core.telegram_turns SET job_id = $1 WHERE id = $2;

-- name: Pending :many
SELECT id FROM core.telegram_turns WHERE payload IS NULL AND failure IS NULL ORDER BY id;

-- name: LockPending :one
SELECT * FROM core.telegram_turns WHERE id = $1 AND payload IS NULL AND failure IS NULL FOR UPDATE;

-- name: Blocked :one
SELECT EXISTS (SELECT 1 FROM core.telegram_turns
    WHERE student_id = $1 AND id < $2 AND payload IS NULL AND failure IS NULL);

-- name: Sources :many
SELECT update_id, message_id, body FROM core.telegram_updates WHERE turn_id = $1 ORDER BY seq;

-- name: Finish :execrows
UPDATE core.telegram_turns SET payload = $1, failure = $2
WHERE id = $3 AND job_id = $4 AND payload IS NULL AND failure IS NULL;

-- name: Frozen :many
SELECT payload FROM core.telegram_turns
WHERE student_id = $1 AND payload IS NOT NULL ORDER BY id;
