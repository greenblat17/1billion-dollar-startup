package integration_test

import (
	"context"
	"slices"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

func TestTelegramSequenceReset(t *testing.T) {
	ctx := t.Context()
	uid := start().SenderID
	commits := 0
	db := database(t, beforeCommit(func(ctx context.Context, c *pgx.Conn) {
		commits++
		if commits == 2 {
			must(t, c.Close(ctx))
		}
	}))
	now := time.Now().Add(-8 * 24 * time.Hour)
	b := &botAPI{t: t, updates: []entity.Update{message(uid, 9000, "/start")}, status: 200}
	p := b.poller(telegramService(t, db, func() time.Time { return now }))
	must(t, p.Poll(ctx))
	b.updates = nil
	must(t, p.Poll(ctx))
	now = now.Add(8 * 24 * time.Hour)
	b.updates = []entity.Update{message(uid, 500, "new sequence")}
	if err := p.Poll(ctx); err == nil || commits != 2 {
		t.Fatalf("expected failed commit on new sequence, commits=%d err=%v", commits, err)
	}
	const count = "SELECT count(*) FROM core.telegram_updates WHERE bot_id=$1 AND update_id=500"
	if value[int](t, db, count, uid) != 0 {
		t.Fatal("uncommitted source visible")
	}
	must(t, p.Poll(ctx))
	b.replay = true
	must(t, p.Poll(ctx))
	b.updates = nil
	must(t, p.Poll(ctx))
	if !slices.Equal(b.offsets, []int64{0, 9001, 0, 0, 501, 501}) || value[int](t, db, count, uid) != 1 {
		t.Fatalf("failed recovery or replay, offsets=%v", b.offsets)
	}
	b.updates = []entity.Update{message(uid, 503, "third"), message(uid, 502, "second")}
	if p.Poll(ctx) == nil {
		t.Fatal("accepted out-of-order response")
	}
	b.updates = nil
	must(t, p.Poll(ctx))
	if b.offsets[len(b.offsets)-1] != 0 || value[int](t, db, "SELECT count(*) FROM core.telegram_updates WHERE bot_id=$1", uid) != 2 {
		t.Fatal("partial ACK or intake of invalid response")
	}
	t.Logf("offsets after reset, rollback, replay and invalid order: %v", b.offsets)
}

const markDeletion = "UPDATE core.students SET deletion_requested_at=now() WHERE telegram_user_id=$1"

func TestTelegramDeletionRestart(t *testing.T) {
	db := database(t, nil)
	db.SetMaxOpenConns(12)
	uid, other := registered(t, db), registered(t, db)
	s := telegramService(t, db, past)
	must(t, s.Accept(t.Context(), message(uid, 1, "original")))
	job := jobID(t, db, uid, 1)
	_, err := db.ExecContext(t.Context(), markDeletion, uid)
	must(t, err)
	stop := runWorker(t, db)
	waitUntil(t, func() bool { return state(t, db, job) != "available" && state(t, db, job) != "running" })
	stop()
	if state(t, db, job) != "cancelled" || len(frozen(t, s, db, uid)) != 0 {
		t.Fatal("pending deletion must cancel freeze")
	}
	must(t, s.Accept(t.Context(), message(other, 2, "next")))
	next := jobID(t, db, other, 2)
	runWorker(t, db)
	waitUntil(t, func() bool { return state(t, db, next) == "completed" })
	if jobID(t, db, uid, 1) != job || !value[bool](t, db, `SELECT r.payload IS NULL AND r.failure IS NOT NULL AND j.attempt=1 AND j.state='cancelled'
 FROM core.telegram_turns r JOIN core.river_job j ON r.job_id=j.id WHERE r.job_id=$1`, job) {
		t.Fatal("cancelled work recovered on restart")
	}
	t.Log("pending deletion cancelled once, no payload after restart; next student completed")
}

func TestTelegramDeletionDuringFreeze(t *testing.T) {
	ctx := t.Context()
	db, worker, observer := database(t, nil), database(t, nil), database(t, nil)
	uid := registered(t, db)
	s := telegramService(t, worker, time.Now)
	must(t, telegramService(t, worker, past).Accept(ctx, message(uid, 1, "original")))
	owner := value[int](t, db, "SELECT pg_backend_pid()")
	pid := value[int](t, worker, "SELECT pg_backend_pid()")
	tx, err := db.BeginTx(ctx, nil)
	must(t, err)
	defer func() { _ = tx.Rollback() }()
	_, err = tx.ExecContext(ctx, markDeletion, uid)
	must(t, err)
	done := make(chan error, 1)
	go func() { done <- freeze(t.Context(), s, worker, uid, 1) }()
	waitUntil(t, func() bool {
		select {
		case err := <-done:
			t.Fatalf("freeze bypassed concurrent deletion: %v", err)
		default:
		}
		return value[bool](t, observer, "SELECT $1 = ANY(pg_blocking_pids($2))", owner, pid)
	})
	must(t, tx.Commit())
	requireDeletionCancellation(t, <-done)
	if len(frozen(t, s, db, uid)) != 0 || !value[bool](t, db, "SELECT failure IS NOT NULL AND payload IS NULL FROM core.telegram_turns WHERE job_id=$1", jobID(t, db, uid, 1)) {
		t.Fatal("missing terminal outcome")
	}
	t.Log("freeze waited for deletion transaction and committed no payload")
}
