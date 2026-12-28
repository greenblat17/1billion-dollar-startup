package integration_test

import (
	"context"
	"database/sql"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

// Hold the target transaction until PostgreSQL confirms the second is waiting.
func raceDeletion(t *testing.T, uid int64, deleteFirst bool, matches func(context.Context, *pgx.Conn) bool, start func(*sql.DB)) {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	del, obs := database(t, nil), database(t, nil)
	did := value[int](t, del, "SELECT pg_backend_pid()")
	if deleteFirst {
		op := database(t, nil)
		pid := value[int](t, op, "SELECT pg_backend_pid()")
		tx, err := del.BeginTx(ctx, nil)
		must(t, err)
		defer func() { _ = tx.Rollback() }()
		_, err = tx.ExecContext(ctx, markDeletion, uid)
		must(t, err)
		start(op)
		waitForBlock(t, obs, did, pid, nil)
		op.SetMaxOpenConns(12)
		must(t, tx.Commit())
		return
	}
	entered, release := make(chan int, 1), make(chan struct{})
	var once sync.Once
	op := database(t, beforeCommit(func(_ context.Context, c *pgx.Conn) {
		select {
		case <-release:
			return
		default:
		}
		if matches != nil && !matches(ctx, c) {
			return
		}
		once.Do(func() {
			entered <- int(c.PgConn().PID())
			select {
			case <-release:
			case <-ctx.Done():
			}
		})
	}))
	op.SetMaxOpenConns(12)
	start(op)
	select {
	case pid := <-entered:
		done := make(chan error, 1)
		go func() { _, err := del.ExecContext(ctx, markDeletion, uid); done <- err }()
		waitForBlock(t, obs, pid, did, done)
		close(release)
		must(t, <-done)
	case <-ctx.Done():
		t.Fatal("operation did not reach commit")
	}
}

func TestTelegramRecoveryAccess(t *testing.T) {
	for _, order := range []string{"deletion-first", "recovery-first"} {
		t.Run(order, func(t *testing.T) {
			db := database(t, nil)
			db.SetMaxOpenConns(12)
			uid, other := registered(t, db), registered(t, db)
			s := telegramService(t, db, past)
			must(t, s.Accept(t.Context(), message(uid, 1, "interrupted")))
			old := jobID(t, db, uid, 1)
			w := child(t, "before")
			waitUntil(t, func() bool { return state(t, db, old) == "running" })
			must(t, w.Process.Kill())
			if w.Wait() == nil {
				t.Fatal("worker survived")
			}
			const info = "SELECT request_id FROM core.telegram_turns WHERE job_id=$1"
			request := value[string](t, db, info, old)
			must(t, s.Accept(t.Context(), message(other, 1, "active")))
			active := jobID(t, db, other, 1)
			var stop func()
			first := order == "deletion-first"
			// Startup can commit replacements for other turns before reaching this one.
			ownerChanged := func(ctx context.Context, c *pgx.Conn) bool {
				var owner int64
				err := c.QueryRow(ctx, "SELECT job_id FROM core.telegram_turns WHERE request_id=$1", request).Scan(&owner)
				if err != nil {
					t.Error(err)
					return false
				}
				t.Logf("target owner before commit: original=%d current=%d", old, owner)
				return owner != old
			}
			raceDeletion(t, uid, first, ownerChanged, func(op *sql.DB) { stop = runWorker(t, op) })
			const failed = "SELECT failure IS NOT NULL AND payload IS NULL FROM core.telegram_turns WHERE request_id=$1"
			waitUntil(t, func() bool { return state(t, db, active) == "completed" && value[bool](t, db, failed, request) })
			stop()
			current := jobID(t, db, uid, 1)
			if (old == current) != first || value[string](t, db, info, current) != request {
				t.Fatalf("unexpected owner or request change %d -> %d", old, current)
			}
			must(t, freeze(t.Context(), s, db, uid, 1))
			must(t, s.Accept(t.Context(), message(other, 2, "restart")))
			next := jobID(t, db, other, 2)
			stop = runWorker(t, db)
			waitUntil(t, func() bool { return state(t, db, next) == "completed" })
			stop()
			count := value[int](t, db, `SELECT count(*) FROM core.river_job WHERE kind='telegram_freeze'
 AND args->>'turn_id'=(SELECT id::text FROM core.telegram_turns WHERE request_id=$1)`, request)
			want := 1
			if !first {
				want = 2
			}
			if count != want || current != jobID(t, db, uid, 1) || !value[bool](t, db, failed, request) || len(frozen(t, s, db, other)) != 2 {
				t.Fatal("restart changed terminal state or blocked active student")
			}
			t.Logf("jobs=%d owner=%d -> %d, stable request, terminal without payload after restart", count, old, current)
		})
	}
}

func TestTelegramFrozenAccess(t *testing.T) {
	for _, order := range []string{"deletion-first", "read-first"} {
		t.Run(order, func(t *testing.T) {
			db := database(t, nil)
			uid, other := registered(t, db), registered(t, db)
			s := telegramService(t, db, past)
			db.SetMaxOpenConns(12)
			must(t, s.Accept(t.Context(), message(uid, 1, "original")))
			must(t, s.Accept(t.Context(), message(other, 1, "active")))
			a, b := jobID(t, db, uid, 1), jobID(t, db, other, 1)
			stop := runWorker(t, db)
			waitUntil(t, func() bool { return state(t, db, a) == "completed" && state(t, db, b) == "completed" })
			stop()
			id := value[string](t, db, "SELECT id FROM core.students WHERE telegram_user_id=$1", uid)
			const stored = "SELECT payload::text FROM core.telegram_turns WHERE student_id=$1"
			original := value[string](t, db, stored, id)
			first := order == "deletion-first"
			done := make(chan error, 1)
			var count int
			raceDeletion(t, uid, first, nil, func(op *sql.DB) {
				reader := telegramService(t, op, time.Now)
				go func() {
					rows, err := reader.Frozen(t.Context(), students.StudentID(id))
					count = len(rows)
					done <- err
				}()
			})
			must(t, <-done)
			if (count == 0) != first || count > 1 {
				t.Fatalf("unexpected concurrent read count %d", count)
			}
			reader := telegramService(t, database(t, nil), time.Now)
			if len(frozen(t, reader, db, uid)) != 0 || len(frozen(t, reader, db, other)) != 1 || value[string](t, db, stored, id) != original {
				t.Fatal("access after deletion, changed payload or blocked active student")
			}
			t.Logf("concurrent read=%d after deletion=0 active=1 stored payload unchanged", count)
		})
	}
}

func TestTelegramDeletionBeforeQuiet(t *testing.T) {
	db := database(t, nil)
	uid := registered(t, db)
	now := time.Now()
	s := telegramService(t, db, func() time.Time { return now })
	must(t, s.Accept(t.Context(), message(uid, 1, "pending")))
	_, err := db.ExecContext(t.Context(), markDeletion, uid)
	must(t, err)
	requireDeletionCancellation(t, freeze(t.Context(), s, db, uid, 1))
	if !value[bool](t, db, "SELECT failure IS NOT NULL AND payload IS NULL FROM core.telegram_turns WHERE job_id=$1", jobID(t, db, uid, 1)) {
		t.Fatal("expected terminal cancellation before quiet window")
	}
}
