package integration_test

import (
	"context"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
)

func TestTelegramStartRollsBackRegistrationAndJob(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	observer := database(t, nil)
	uid := start().SenderID
	update := message(uid, 1, "/start")
	const jobs = "SELECT count(*) FROM core.river_job WHERE kind='telegram_freeze'"
	const turns = "SELECT count(*) FROM core.telegram_turns"
	const updates = "SELECT count(*) FROM core.telegram_updates WHERE bot_id=$1"
	beforeJobs := value[int](t, observer, jobs)
	beforeTurns := value[int](t, observer, turns)
	check := func(want int) {
		t.Helper()
		gotUpdates := value[int](t, observer, updates, uid)
		gotTurns := value[int](t, observer, turns) - beforeTurns
		gotJobs := value[int](t, observer, jobs) - beforeJobs
		if gotUpdates != want || gotTurns != want || gotJobs != want {
			t.Fatalf("updates=%d turns=%d jobs=%d, want %d each", gotUpdates, gotTurns, gotJobs, want)
		}
	}

	commits := 0
	broken := database(t, beforeCommit(func(ctx context.Context, conn *pgx.Conn) {
		commits++
		if err := conn.Close(ctx); err != nil {
			t.Error(err)
		}
	}))
	if err := telegramService(t, broken, time.Now).Accept(ctx, update); err == nil || commits != 1 {
		t.Fatalf("expected a failed commit, commits=%d err=%v", commits, err)
	}
	checkRegistration(t, observer, uid, "")
	check(0)

	live := telegramService(t, observer, time.Now)
	must(t, live.Accept(ctx, update))
	must(t, live.Accept(ctx, update))
	check(1)
	const linked = `SELECT count(*) FROM core.students s
  JOIN core.telegram_turns r ON r.student_id=s.id
  JOIN core.telegram_updates u ON u.turn_id=r.id
  JOIN core.river_job j ON j.id=r.job_id
  WHERE s.telegram_user_id=$1 AND u.bot_id=$1 AND u.update_id=1 AND j.kind='telegram_freeze'`
	if value[int](t, observer, linked, uid) != 1 {
		t.Fatal("retry did not link the student, update, turn and River job")
	}
}
