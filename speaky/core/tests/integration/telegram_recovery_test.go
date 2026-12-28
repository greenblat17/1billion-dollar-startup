package integration_test

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"reflect"
	"testing"
	"time"

	"github.com/riverqueue/river"
	"github.com/riverqueue/river/riverdriver/riverdatabasesql"
	"github.com/riverqueue/river/rivertype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/worker"
)

func past() time.Time { return time.Now().Add(-time.Hour) }

func runWorker(t *testing.T, db *sql.DB, hooks ...rivertype.Middleware) func() {
	t.Helper()
	ctx, cancel := context.WithCancel(t.Context())
	s, err := app.NewDependencies(db).NewTelegramWorker(time.Now, hooks...)
	must(t, err)
	done := make(chan error, 1)
	go func() { done <- s.Run(ctx); close(done) }()
	stop := func() {
		cancel()
		select {
		case err := <-done:
			must(t, err)
		case <-time.After(10 * time.Second):
			t.Fatal("worker shutdown timeout")
		}
	}
	t.Cleanup(stop)
	return stop
}

func jobID(t *testing.T, db *sql.DB, uid, id int64) int64 {
	t.Helper()
	return value[int64](t, db, `SELECT r.job_id FROM core.telegram_turns r JOIN core.telegram_updates u ON u.turn_id=r.id WHERE u.bot_id=$1 AND u.update_id=$2`, uid, id)
}

func state(t *testing.T, db *sql.DB, job int64) string {
	t.Helper()
	return value[string](t, db, "SELECT state::text FROM core.river_job WHERE id=$1", job)
}

func TestTelegramOrderAndFailure(t *testing.T) {
	db := database(t, nil)
	db.SetMaxOpenConns(12)
	a, b := registered(t, db), registered(t, db)
	s := telegramService(t, db, past)
	for _, uid := range []int64{a, b} {
		for id := int64(1); id <= 2; id++ {
			must(t, s.Accept(t.Context(), message(uid, id, "/start")))
		}
	}
	first, second, other, broken := jobID(t, db, a, 1), jobID(t, db, a, 2), jobID(t, db, b, 1), jobID(t, db, b, 2)
	_, err := db.ExecContext(t.Context(), "UPDATE core.telegram_updates SET body='' WHERE bot_id=$1 AND update_id=2", b)
	must(t, err)
	release := make(chan struct{})
	stop := runWorker(t, db, river.WorkerMiddlewareFunc(func(ctx context.Context, j *rivertype.JobRow, next func(context.Context) error) error {
		if j.ID == first {
			select {
			case <-release:
			case <-ctx.Done():
				return ctx.Err()
			}
		}
		return next(ctx)
	}))
	waitUntil(t, func() bool {
		return state(t, db, other) == "completed" && state(t, db, broken) == "discarded" && value[bool](t, db, `SELECT metadata ? 'snoozes' AND attempt=0 FROM core.river_job WHERE id=$1`, second)
	})
	if len(frozen(t, s, db, a)) != 0 || len(frozen(t, s, db, b)) != 1 {
		t.Fatal("reordered work")
	}
	close(release)
	waitUntil(t, func() bool { return state(t, db, second) == "completed" })
	turns := frozen(t, s, db, a)
	if len(turns) != 2 || turns[0].Input.UpdateID != "1" || turns[1].Input.UpdateID != "2" {
		t.Fatal(turns)
	}
	stop()
	must(t, s.Accept(t.Context(), message(b, 3, "/start")))
	next := jobID(t, db, b, 3)
	runWorker(t, db)
	waitUntil(t, func() bool { return state(t, db, next) == "completed" })
	if jobID(t, db, b, 2) != broken || !value[bool](t, db, `SELECT j.attempt=1 AND j.max_attempts=1 AND r.failure='invalid turn sources' AND r.payload IS NULL FROM core.telegram_turns r JOIN core.river_job j ON r.job_id=j.id WHERE j.id=$1`, broken) {
		t.Fatal("failure lost or retried")
	}
	turns = frozen(t, s, db, b)
	if len(turns) != 2 || turns[1].Input.UpdateID != "3" {
		t.Fatal(turns)
	}
	t.Log("A2 snoozed at attempt 0; B1 completed; B2 discarded once; B3 completed after restart")
}

func crashWorker(t *testing.T, target string) {
	db := database(t, nil)
	db.SetMaxOpenConns(12)
	s, err := app.NewDependencies(db).NewTelegramWorker(time.Now, river.WorkerMiddlewareFunc(func(ctx context.Context, j *rivertype.JobRow, next func(context.Context) error) error {
		var args worker.FreezeArgs
		if err := json.Unmarshal(j.EncodedArgs, &args); err != nil {
			return err
		}
		if fmt.Sprint(args.TurnID) == target {
			if err := next(ctx); err != nil {
				return err
			}
			os.Exit(42)
		}
		if target == "before" {
			<-ctx.Done()
			return ctx.Err()
		}
		return next(ctx)
	}))
	must(t, err)
	t.Fatal(s.Run(t.Context()))
}

func child(t *testing.T, target string) *exec.Cmd {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), 20*time.Second)
	t.Cleanup(cancel)
	cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestTelegramHandover$")
	cmd.Env = append(os.Environ(), "TG08_CRASH="+target)
	cmd.Stderr = os.Stderr
	must(t, cmd.Start())
	return cmd
}

func TestTelegramHandover(t *testing.T) {
	if target := os.Getenv("TG08_CRASH"); target != "" {
		crashWorker(t, target)
		return
	}
	db := database(t, nil)
	db.SetMaxOpenConns(12)
	uid := registered(t, db)
	s := telegramService(t, db, past)
	for id := int64(1); id <= 2; id++ {
		must(t, s.Accept(t.Context(), message(uid, id, fmt.Sprint(id))))
	}
	original := jobID(t, db, uid, 1)
	request := value[string](t, db, "SELECT request_id FROM core.telegram_turns WHERE job_id=$1", original)
	workers := river.NewWorkers()
	river.AddWorker(workers, worker.NewFreeze(s))
	release := make(chan struct{})
	w1, err := river.NewClient(riverdatabasesql.New(db), &river.Config{Schema: "core", Workers: workers, PollOnly: true, Queues: map[string]river.QueueConfig{"telegram": {MaxWorkers: 1}}, Middleware: []rivertype.Middleware{river.WorkerMiddlewareFunc(func(ctx context.Context, j *rivertype.JobRow, next func(context.Context) error) error {
		if j.ID == original {
			select {
			case <-release:
			case <-ctx.Done():
				return ctx.Err()
			}
		}
		return next(ctx)
	})}})
	must(t, err)
	must(t, w1.Start(t.Context()))
	t.Cleanup(func() { _ = w1.StopAndCancel(context.Background()) })
	waitUntil(t, func() bool { return state(t, db, original) == "running" })
	w2 := child(t, "before")
	var second int64
	waitUntil(t, func() bool {
		second = jobID(t, db, uid, 1)
		return second != original && state(t, db, second) == "running"
	})
	close(release)
	waitUntil(t, func() bool { return state(t, db, original) == "cancelled" })
	if len(frozen(t, s, db, uid)) != 0 {
		t.Fatal("stale worker committed")
	}
	must(t, w1.Stop(t.Context()))
	must(t, w2.Process.Kill())
	if w2.Wait() == nil {
		t.Fatal("expected worker interruption")
	}
	if state(t, db, second) != "running" {
		t.Fatal("W2 did not stop inside River")
	}
	// The next process exits between the durable freeze and River acknowledgement.
	w3 := child(t, fmt.Sprint(value[int64](t, db, "SELECT id FROM core.telegram_turns WHERE job_id=$1", second)))
	err = w3.Wait()
	var exit *exec.ExitError
	if !errors.As(err, &exit) || exit.ExitCode() != 42 {
		t.Fatalf("crash after commit: %v", err)
	}
	third := jobID(t, db, uid, 1)
	if third == second || state(t, db, third) != "running" {
		t.Fatal("missing recovery before acknowledgement")
	}
	before := frozen(t, s, db, uid)
	expectBatches(t, s, db, uid, []int64{1, 2})
	if before[0].RequestID != request {
		t.Fatal("request changed")
	}
	must(t, s.Accept(t.Context(), message(uid, 3, "3")))
	next := jobID(t, db, uid, 3)
	runWorker(t, db)
	waitUntil(t, func() bool { return state(t, db, next) == "completed" })
	restarted := telegramService(t, db, time.Now)
	must(t, freeze(t.Context(), restarted, db, uid, 1))
	expectBatches(t, restarted, db, uid, []int64{1, 2}, []int64{3})
	if !reflect.DeepEqual(before, frozen(t, restarted, db, uid)[:1]) || jobID(t, db, uid, 1) != third {
		t.Fatal("frozen batch changed")
	}
	t.Logf("jobs %d -> %d -> %d, stable request, single frozen effect before River ack", original, second, third)
}
