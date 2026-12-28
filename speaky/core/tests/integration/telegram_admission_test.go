package integration_test

import (
	"context"
	"database/sql"
	"slices"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

func waitForBlock(t *testing.T, observer *sql.DB, blocker, waiter int, done <-chan error) {
	t.Helper()
	waitUntil(t, func() bool {
		select {
		case err := <-done:
			t.Fatalf("operation returned before lock barrier: %v", err)
		default:
		}
		return value[bool](t, observer, "SELECT $1 = ANY(pg_blocking_pids($2))", blocker, waiter)
	})
}

func checkReceipt(t *testing.T, db *sql.DB, bot, id int64) {
	t.Helper()
	if !value[bool](t, db, `SELECT chat_id=0 AND message_id=0 AND body='' AND turn_id IS NULL
 FROM core.telegram_updates WHERE bot_id=$1 AND update_id=$2`, bot, id) {
		t.Fatalf("unexpected retained content or turn for update %d", id)
	}
}

func TestTelegramDeletionFreezeIntake(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 20*time.Second)
	defer cancel()
	del, work, ing, obs := database(t, nil), database(t, nil), database(t, nil), database(t, nil)
	uid, other := registered(t, obs), registered(t, obs)
	s := telegramService(t, obs, past)
	must(t, s.Accept(ctx, message(uid, 1, "first")))
	first := jobID(t, obs, uid, 1)
	did := value[int](t, del, "SELECT pg_backend_pid()")
	wid := value[int](t, work, "SELECT pg_backend_pid()")
	iid := value[int](t, ing, "SELECT pg_backend_pid()")
	tx, err := del.BeginTx(ctx, nil)
	must(t, err)
	defer func() { _ = tx.Rollback() }()
	_, err = tx.ExecContext(ctx, markDeletion, uid)
	must(t, err)

	worker := telegramService(t, work, time.Now)
	frozenDone := make(chan error, 1)
	go func() { frozenDone <- freeze(t.Context(), worker, work, uid, 1) }()
	waitForBlock(t, obs, did, wid, frozenDone)
	api := &botAPI{t: t, updates: []entity.Update{message(uid, 2, "during")}, status: 200}
	poller := api.poller(telegramService(t, ing, time.Now))
	intakeDone := make(chan error, 1)
	go func() { intakeDone <- poller.Poll(ctx) }()
	waitForBlock(t, obs, wid, iid, intakeDone)

	must(t, s.Accept(ctx, message(other, 1, "independent")))
	must(t, freeze(t.Context(), telegramService(t, obs, time.Now), obs, other, 1))
	if len(frozen(t, s, obs, other)) != 1 {
		t.Fatal("other student did not complete")
	}
	const jobs = "SELECT count(*) FROM core.river_job WHERE kind='telegram_freeze'"
	before := value[int](t, obs, jobs)
	must(t, tx.Commit())
	requireDeletionCancellation(t, <-frozenDone)
	must(t, <-intakeDone)
	api.updates = []entity.Update{message(uid, 3, "after"), message(uid, 4, "/start")}
	must(t, poller.Poll(ctx))
	api.updates = nil
	must(t, poller.Poll(ctx))
	if !slices.Equal(api.offsets, []int64{0, 3, 5}) {
		t.Fatal(api.offsets)
	}

	replay := &botAPI{t: t, status: 200, updates: []entity.Update{message(uid, 2, "during"), message(uid, 3, "after"), message(uid, 4, "/start")}}
	must(t, replay.poller(telegramService(t, ing, time.Now)).Poll(ctx))
	for _, id := range []int64{2, 3, 4} {
		checkReceipt(t, obs, uid, id)
	}
	if value[int](t, obs, jobs) != before || value[int](t, obs, `SELECT count(*) FROM core.telegram_turns r JOIN core.students s ON r.student_id=s.id WHERE s.telegram_user_id=$1`, uid) != 1 {
		t.Fatal("deletion admitted a new turn or job")
	}
	if !value[bool](t, obs, "SELECT deletion_requested_at IS NOT NULL FROM core.students WHERE telegram_user_id=$1", uid) {
		t.Fatal("start reopened profile")
	}
	obs.SetMaxOpenConns(12)
	stop := runWorker(t, obs)
	waitUntil(t, func() bool { return state(t, obs, first) == "completed" })
	stop()
	if value[int](t, obs, jobs) != before || len(frozen(t, s, obs, uid)) != 0 {
		t.Fatal("worker restart recreated work")
	}
	t.Log("deletion blocked freeze, freeze blocked intake; other student completed; offsets 0,3,5; only receipts after deletion and restart")
}

func TestTelegramDeletionBeforeAdmission(t *testing.T) {
	for _, tc := range []struct {
		name, body string
		open       bool
	}{{"first", "hello", false}, {"extend", "again", true}, {"start", "/start", false}} {
		t.Run(tc.name, func(t *testing.T) {
			ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
			defer cancel()
			del, ing, obs := database(t, nil), database(t, nil), database(t, nil)
			uid := registered(t, obs)
			now := time.Now().UTC().Truncate(time.Microsecond)
			s := telegramService(t, ing, func() time.Time { return now })
			if tc.open {
				must(t, s.Accept(ctx, message(uid, 1, "before")))
				now = now.Add(time.Second)
			}
			const jobs = "SELECT count(*) FROM core.river_job WHERE kind='telegram_freeze'"
			before := value[int](t, obs, jobs)
			did := value[int](t, del, "SELECT pg_backend_pid()")
			iid := value[int](t, ing, "SELECT pg_backend_pid()")
			tx, err := del.BeginTx(ctx, nil)
			must(t, err)
			defer func() { _ = tx.Rollback() }()
			_, err = tx.ExecContext(ctx, markDeletion, uid)
			must(t, err)
			done := make(chan error, 1)
			go func() { done <- s.Accept(ctx, message(uid, 2, tc.body)) }()
			waitForBlock(t, obs, did, iid, done)
			must(t, tx.Commit())
			must(t, <-done)
			checkReceipt(t, obs, uid, 2)
			if value[int](t, obs, jobs) != before {
				t.Fatal("unexpected River job")
			}
			if tc.open && !value[time.Time](t, obs, "SELECT due_at FROM core.telegram_turns WHERE job_id=$1", jobID(t, obs, uid, 1)).Equal(now.Add(time.Second)) {
				t.Fatal("late input extended the open window")
			}
		})
	}
}

func TestTelegramAdmissionBeforeDeletion(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	del, obs := database(t, nil), database(t, nil)
	uid := registered(t, obs)
	entered, release := make(chan int, 1), make(chan struct{})
	ing := database(t, beforeCommit(func(ctx context.Context, c *pgx.Conn) {
		entered <- int(c.PgConn().PID())
		select {
		case <-release:
		case <-ctx.Done():
		}
	}))
	s := telegramService(t, ing, past)
	intakeDone := make(chan error, 1)
	go func() { intakeDone <- s.Accept(ctx, message(uid, 1, "before")) }()
	var iid int
	select {
	case iid = <-entered:
	case err := <-intakeDone:
		t.Fatalf("no intake barrier: %v", err)
	case <-ctx.Done():
		t.Fatal(ctx.Err())
	}
	did := value[int](t, del, "SELECT pg_backend_pid()")
	deleted := make(chan error, 1)
	go func() { _, err := del.ExecContext(ctx, markDeletion, uid); deleted <- err }()
	waitForBlock(t, obs, iid, did, deleted)
	close(release)
	must(t, <-intakeDone)
	must(t, <-deleted)
	if !value[bool](t, obs, "SELECT turn_id IS NOT NULL AND body='before' FROM core.telegram_updates WHERE bot_id=$1", uid) {
		t.Fatal("lost admitted input")
	}
	requireDeletionCancellation(t, freeze(t.Context(), telegramService(t, obs, time.Now), obs, uid, 1))
	if len(frozen(t, s, obs, uid)) != 0 {
		t.Fatal("published deleted student's turn")
	}
	t.Log("deletion waited for intake commit; later freeze denied")
}
