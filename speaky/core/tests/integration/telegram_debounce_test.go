package integration_test

import (
	"context"
	"database/sql"
	"errors"
	"reflect"
	"slices"
	"strconv"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/riverqueue/river"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/service"
)

func expectBatches(t *testing.T, s *service.Service, db *sql.DB, uid int64, groups ...[]int64) {
	t.Helper()
	turns := frozen(t, s, db, uid)
	if len(turns) != len(groups) {
		t.Fatalf("turns=%v wanted %v", turns, groups)
	}
	for i, ids := range groups {
		var expected []dto.Message
		for _, id := range ids {
			expected = append(expected, dto.Message{UpdateID: strconv.FormatInt(id, 10), MessageID: strconv.FormatInt(id+100, 10), Text: strconv.FormatInt(id, 10)})
		}
		if turns[i].Input.Type != "batch" || !slices.Equal(turns[i].Input.Messages, expected) {
			t.Fatalf("got %+v want %+v", turns[i], expected)
		}
	}
}

func registered(t *testing.T, db *sql.DB) int64 {
	uid := start().SenderID
	_, err := db.ExecContext(t.Context(), "INSERT INTO core.students(telegram_user_id) VALUES($1)", uid)
	must(t, err)
	return uid
}

func TestTelegramWindows(t *testing.T) {
	db := database(t, nil)
	a, b := registered(t, db), registered(t, db)
	base := time.Now().UTC().Truncate(time.Microsecond)
	now := base
	s := telegramService(t, db, func() time.Time { return now })
	send := func(uid, id int64, at time.Duration) {
		t.Helper()
		now = base.Add(at)
		must(t, s.Accept(t.Context(), message(uid, id, strconv.FormatInt(id, 10))))
	}
	early := func(uid, id int64, at time.Duration) {
		t.Helper()
		now = base.Add(at)
		var wait *river.JobSnoozeError
		if err := freeze(t.Context(), s, db, uid, id); !errors.As(err, &wait) || wait.Duration != time.Microsecond {
			t.Fatalf("expected 1us snooze: %v", err)
		}
	}
	send(a, 1, 0)
	send(b, 11, time.Second)
	send(a, 2, 2*time.Second-time.Microsecond)
	early(b, 11, 3*time.Second-time.Microsecond)
	now = base.Add(3 * time.Second)
	must(t, freeze(t.Context(), s, db, b, 11))
	expectBatches(t, s, db, b, []int64{11})
	early(a, 1, 4*time.Second-2*time.Microsecond)
	send(a, 3, 4*time.Second-time.Microsecond)
	must(t, freeze(t.Context(), s, db, a, 1))
	expectBatches(t, s, db, a, []int64{1, 2})
	if frozen(t, s, db, b)[0].RequestID == frozen(t, s, db, a)[0].RequestID {
		t.Fatal("shared ID")
	}
	for i := int64(4); i <= 10; i++ {
		send(a, i, time.Duration(i+1)*time.Second-time.Microsecond)
	}
	early(a, 3, 12*time.Second-2*time.Microsecond)
	send(a, 11, 12*time.Second-time.Microsecond)
	must(t, freeze(t.Context(), s, db, a, 3))
	now = now.Add(2 * time.Second)
	must(t, freeze(t.Context(), s, db, a, 11))
	expectBatches(t, s, db, a, []int64{1, 2}, []int64{3, 4, 5, 6, 7, 8, 9, 10}, []int64{11})
}

func TestTelegramFreezeBarrier(t *testing.T) {
	db := database(t, nil)
	uid := registered(t, db)
	now := time.Now().UTC().Truncate(time.Microsecond)
	s := telegramService(t, db, func() time.Time { return now })
	must(t, s.Accept(t.Context(), message(uid, 1, "1")))
	now = now.Add(2 * time.Second)
	entered, release := make(chan uint32, 1), make(chan struct{})
	defer func() { close(release) }()
	worker := telegramService(t, database(t, beforeCommit(func(ctx context.Context, c *pgx.Conn) {
		entered <- c.PgConn().PID()
		select {
		case <-release:
		case <-time.After(10 * time.Second):
			t.Error("freeze barrier timeout")
		}
	})), func() time.Time { return now })
	pid := value[int](t, db, "SELECT pg_backend_pid()")
	done := make(chan error, 1)
	go func() { done <- freeze(t.Context(), worker, db, uid, 1) }()
	var owner uint32
	select {
	case owner = <-entered:
	case err := <-done:
		t.Fatalf("no freeze barrier: %v", err)
	case <-time.After(5 * time.Second):
		t.Fatal("timeout")
	}
	incoming := make(chan error, 1)
	go func() { incoming <- s.Accept(t.Context(), message(uid, 2, "2")) }()
	observer := database(t, nil)
	waitUntil(t, func() bool { return value[bool](t, observer, "SELECT $1 = ANY(pg_blocking_pids($2))", owner, pid) })
	release <- struct{}{}
	must(t, <-done)
	must(t, <-incoming)
	before := frozen(t, s, db, uid)
	must(t, s.Accept(t.Context(), message(uid, 3, "3")))
	now = now.Add(2 * time.Second)
	must(t, freeze(t.Context(), s, db, uid, 2))
	expectBatches(t, s, db, uid, []int64{1}, []int64{2, 3})
	if !reflect.DeepEqual(before, frozen(t, s, db, uid)[:1]) {
		t.Fatal("first turn changed")
	}
}

func waitUntil(t *testing.T, condition func() bool) {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for !condition() {
		if time.Now().After(deadline) {
			t.Fatal("condition timed out")
		}
		time.Sleep(10 * time.Millisecond)
	}
}
