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

-- name: CreateResponse :exec
INSERT INTO core.telegram_responses(turn_id, job_id) VALUES ($1, $2);

-- name: UnfinishedDispatches :many
SELECT r.turn_id, ''::text AS delivery_id, r.job_id
FROM core.telegram_responses r WHERE r.agent_turn_id IS NULL AND r.failure IS NULL
UNION ALL
SELECT d.turn_id, d.delivery_id, d.job_id FROM core.telegram_deliveries d
WHERE d.receipt_status IS NULL AND (d.message_id IS NOT NULL OR d.outcome IS NULL);

-- name: ReplaceResponseJob :execrows
UPDATE core.telegram_responses SET job_id = $1 WHERE turn_id = $2
AND job_id IS NOT DISTINCT FROM sqlc.narg(previous_job)::bigint AND agent_turn_id IS NULL AND failure IS NULL;

-- name: ReplaceDeliveryJob :execrows
UPDATE core.telegram_deliveries SET job_id = $1 WHERE delivery_id = $2
AND job_id IS NOT DISTINCT FROM sqlc.narg(previous_job)::bigint AND receipt_status IS NULL
AND (message_id IS NOT NULL OR outcome IS NULL);

-- name: LockResponse :one
SELECT t.request_id,t.student_id,t.payload,r.lookup,r.attempts,
    EXISTS (SELECT 1 FROM core.telegram_responses p JOIN core.telegram_turns u ON u.id=p.turn_id
        WHERE u.student_id=t.student_id AND u.id<t.id AND p.agent_turn_id IS NULL AND p.failure IS NULL) AS blocked
FROM core.telegram_responses r JOIN core.telegram_turns t ON t.id=r.turn_id
WHERE r.turn_id=$1 AND r.job_id=$2 AND r.agent_turn_id IS NULL AND r.failure IS NULL
FOR UPDATE OF r;

-- name: BeginRequest :exec
UPDATE core.telegram_responses SET lookup=true WHERE turn_id=$1;

-- name: RetryRequest :execrows
UPDATE core.telegram_responses SET lookup=$1, attempts=attempts+1
WHERE turn_id=$2 AND job_id=$3 AND failure IS NULL AND agent_turn_id IS NULL;

-- name: FinishResponse :execrows
UPDATE core.telegram_responses SET agent_turn_id=$1, failure=$2, attempts=$3
WHERE turn_id=$4 AND job_id=$5 AND failure IS NULL AND agent_turn_id IS NULL;

-- name: AddDelivery :one
INSERT INTO core.telegram_deliveries(turn_id,position_index,message_id,body,workflow_id,trial_lesson_id)
VALUES ($1,$2,$3,$4,$5,(
    SELECT l.id FROM core.lessons l JOIN core.telegram_turns t ON t.student_id=l.student_id
    WHERE t.id=$1 AND l.id=sqlc.arg(trial_lesson_id)::text AND l.lesson_type='trial'
)) RETURNING delivery_id;

-- name: LockDelivery :one
SELECT d.*, t.student_id,t.request_id,r.agent_turn_id,u.bot_id,u.chat_id,
    EXISTS (SELECT 1 FROM core.telegram_deliveries p JOIN core.telegram_turns prior ON prior.id=p.turn_id
        WHERE prior.student_id=t.student_id AND (p.turn_id,p.position_index)<(d.turn_id,d.position_index)
        AND p.outcome IS NULL AND p.receipt_status IS NULL) AS blocked
FROM core.telegram_deliveries d
JOIN core.telegram_responses r ON d.turn_id=r.turn_id
JOIN core.telegram_turns t ON t.id=d.turn_id
JOIN core.telegram_updates u ON u.turn_id=t.id
WHERE d.delivery_id=$1 AND d.job_id=$2 AND d.receipt_status IS NULL
AND (d.message_id IS NOT NULL OR d.outcome IS NULL)
ORDER BY u.seq LIMIT 1 FOR UPDATE OF d;

-- name: ReserveDelivery :execrows
UPDATE core.telegram_deliveries SET reserved_until=$1
WHERE delivery_id=$2 AND reserved_until IS NULL AND outcome IS NULL;

-- name: RecordDelivery :execrows
UPDATE core.telegram_deliveries SET outcome=$1,external_id=$2
WHERE delivery_id=$3 AND reserved_until IS NOT NULL AND receipt_status IS NULL
AND (outcome IS NULL OR (message_id IS NULL AND outcome='unknown' AND $1='accepted'));

-- name: ConfirmLate :execrows
UPDATE core.telegram_deliveries SET outcome='accepted',external_id=$1,receipt_status=NULL,receipt_attempts=0,job_id=$2
WHERE delivery_id=$3 AND message_id IS NOT NULL AND outcome='unknown' AND receipt_status IS DISTINCT FROM 'cancelled';

-- name: BeginReceipt :exec
UPDATE core.telegram_deliveries SET receipt_attempts=receipt_attempts+1 WHERE delivery_id=$1;

-- name: FinishReceipt :execrows
UPDATE core.telegram_deliveries SET receipt_status=$1
WHERE delivery_id=$2 AND job_id=$3 AND receipt_status IS NULL;
