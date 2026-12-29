package integration_test

import (
	"context"
	"database/sql"
	"errors"
	"math/rand/v2"
	"os"
	"reflect"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/stdlib"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/service"
)

func studentService(pool *sql.DB) *service.Service {
	return app.NewDependencies(pool).Students
}

func database(t *testing.T, tracer pgx.QueryTracer) *sql.DB {
	t.Helper()
	url := os.Getenv("TG07_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("TG07_TEST_DATABASE_URL unset: requires a migrated, isolated PostgreSQL database")
	}
	config, err := pgx.ParseConfig(url)
	if err != nil {
		t.Fatal("invalid TG07_TEST_DATABASE_URL")
	}
	config.Tracer = tracer
	db := stdlib.OpenDB(*config)
	db.SetMaxOpenConns(1)
	t.Cleanup(func() {
		if err := db.Close(); err != nil {
			t.Error(err)
		}
	})
	return db
}

func start() dto.TelegramUpdate {
	uid := 1 + rand.Int64N(1<<52-1)
	return dto.TelegramUpdate{VerifiedUserID: uid, SenderID: uid, IsStart: true}
}

func resolve(t *testing.T, svc *service.Service, update dto.TelegramUpdate) entity.StudentID {
	t.Helper()
	id, err := svc.ResolveStudent(t.Context(), update)
	if err != nil || id == "" || string(id) == strconv.FormatInt(update.SenderID, 10) {
		t.Fatalf("expected a Core ID, got %q, err=%v", id, err)
	}
	return id
}

func checkRegistration(t *testing.T, db *sql.DB, uid int64, want entity.StudentID) {
	t.Helper()
	var count int
	var id string
	err := db.QueryRowContext(t.Context(),
		"SELECT count(*), coalesce(min(id), '') FROM core.students WHERE telegram_user_id = $1", uid,
	).Scan(&count, &id)
	expected := 1
	if want == "" {
		expected = 0
	}
	if err != nil || count != expected || id != string(want) {
		t.Fatalf("registration rows=%d id=%q err=%v, want %d rows with id=%q", count, id, err, expected, want)
	}
}

func TestStartPreservesProfileAndCurrentGoal(t *testing.T) {
	ctx := t.Context()
	db := database(t, nil)
	svc := studentService(db)
	a, b := start(), start()
	id := resolve(t, svc, a)
	checkRegistration(t, db, a.SenderID, id)

	_, err := db.ExecContext(ctx, "INSERT INTO core.students (telegram_user_id) VALUES ($1)", a.SenderID)
	var duplicate *pgconn.PgError
	if !errors.As(err, &duplicate) || duplicate.Code != "23505" {
		t.Fatalf("expected duplicate identity rejection, got %v", err)
	}
	if _, err := db.ExecContext(ctx, "UPDATE core.students SET current_cefr='B2' WHERE id=$1", id); err != nil {
		t.Fatal(err)
	}
	var goalID string
	err = db.QueryRowContext(ctx, `
		WITH added AS (
			INSERT INTO core.learning_goals (student_id, category_id, original_text, active)
			VALUES ($1, 'fixture-category', 'Previous', false),
			       ($1, 'fixture-category', 'Interview', true)
			RETURNING id, active
		)
		SELECT id FROM added WHERE active`, id).Scan(&goalID)
	if err != nil {
		t.Fatal(err)
	}

	if got := resolve(t, svc, a); got != id {
		t.Fatalf("repeat /start changed id from %q to %q", id, got)
	}
	a.IsStart = false
	if got := resolve(t, svc, a); got != id {
		t.Fatalf("message resolved to %q, want %q", got, id)
	}
	other := resolve(t, svc, b)
	if other == id {
		t.Fatal("different identities resolved to the same student")
	}
	checkRegistration(t, db, a.SenderID, id)
	checkRegistration(t, db, b.SenderID, other)
	profile, err := svc.GetContext(ctx, id)
	if err != nil || profile.StudentID != id || profile.CurrentCEFR == nil || *profile.CurrentCEFR != "B2" {
		t.Fatalf("profile changed on repeat: %+v err=%v", profile, err)
	}
	if profile.Goal == nil || profile.Goal.GoalID != goalID || profile.Goal.CategoryID != "fixture-category" || profile.Goal.OriginalText != "Interview" {
		t.Fatalf("wrong active goal after repeat: %+v", profile.Goal)
	}
	empty, err := svc.GetContext(ctx, other)
	want := entity.StudentContext{StudentID: other, Profile: entity.Profile{SelfReportedSkills: []entity.SelfReportedSkill{}}}
	if err != nil || !reflect.DeepEqual(empty, want) {
		t.Fatalf("other student inherited data: %+v err=%v", empty, err)
	}
}

func TestResolveRejectsUntrustedOrUnregisteredMessages(t *testing.T) {
	ctx := t.Context()
	db := database(t, nil)
	svc := studentService(db)
	known, unknown := start(), start()
	id := resolve(t, svc, known)
	if _, err := db.ExecContext(ctx, "UPDATE core.students SET current_cefr='B1' WHERE id=$1", id); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		name   string
		update dto.TelegramUpdate
		want   error
	}{
		{"ordinary message", dto.TelegramUpdate{VerifiedUserID: unknown.SenderID, SenderID: unknown.SenderID}, entity.ErrNotFound},
		{"unverified start", dto.TelegramUpdate{SenderID: unknown.SenderID, IsStart: true}, entity.ErrUntrustedIdentity},
		{"spoofed start", dto.TelegramUpdate{VerifiedUserID: known.SenderID, SenderID: unknown.SenderID, IsStart: true}, entity.ErrUntrustedIdentity},
		{"spoofed lookup", dto.TelegramUpdate{VerifiedUserID: unknown.SenderID, SenderID: known.SenderID}, entity.ErrUntrustedIdentity},
		{"absent identity", dto.TelegramUpdate{IsStart: true}, entity.ErrUntrustedIdentity},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got, err := svc.ResolveStudent(t.Context(), tc.update)
			if got != "" || !errors.Is(err, tc.want) {
				t.Fatalf("got id=%q err=%v, want no ID and %v", got, err, tc.want)
			}
			checkRegistration(t, db, unknown.SenderID, "")
			checkRegistration(t, db, known.SenderID, id)
			profile, err := svc.GetContext(t.Context(), id)
			if err != nil || profile.StudentID != id || profile.CurrentCEFR == nil || *profile.CurrentCEFR != "B1" || profile.Goal != nil {
				t.Fatalf("existing profile changed: %+v err=%v", profile, err)
			}
		})
	}
}

type beforeCommit func(context.Context, *pgx.Conn)

func (f beforeCommit) TraceQueryStart(ctx context.Context, conn *pgx.Conn, data pgx.TraceQueryStartData) context.Context {
	if strings.EqualFold(data.SQL, "commit") {
		f(ctx, conn)
	}
	return ctx
}

func (beforeCommit) TraceQueryEnd(context.Context, *pgx.Conn, pgx.TraceQueryEndData) {}

func TestRegistrationRollsBackOnDisconnectBeforeCommit(t *testing.T) {
	ctx := t.Context()
	update := start()
	disconnected := false
	broken := database(t, beforeCommit(func(ctx context.Context, conn *pgx.Conn) {
		if err := conn.Close(ctx); err != nil {
			t.Error(err)
		}
		disconnected = true
	}))
	id, err := studentService(broken).ResolveStudent(ctx, update)
	if !disconnected || err == nil || id != "" {
		t.Fatalf("disconnected=%v, registration id=%q err=%v", disconnected, id, err)
	}
	db := database(t, nil)
	checkRegistration(t, db, update.SenderID, "")
	retry := resolve(t, studentService(db), update)
	checkRegistration(t, db, update.SenderID, retry)
}

func TestConcurrentStartsBeforeFirstCommit(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 10*time.Second)
	defer cancel()
	update := start()
	committing := make(chan uint32, 1)
	release := make(chan struct{})
	first := database(t, beforeCommit(func(ctx context.Context, conn *pgx.Conn) {
		committing <- conn.PgConn().PID()
		select {
		case <-release:
		case <-ctx.Done():
		}
	}))
	second, observer := database(t, nil), database(t, nil)
	var secondPID int
	if err := second.QueryRowContext(ctx, "SELECT pg_backend_pid()").Scan(&secondPID); err != nil {
		t.Fatal(err)
	}
	type result struct {
		id  entity.StudentID
		err error
	}
	run := func(db *sql.DB) <-chan result {
		done := make(chan result, 1)
		go func() {
			id, err := studentService(db).ResolveStudent(ctx, update)
			done <- result{id, err}
		}()
		return done
	}
	a := run(first)
	var firstPID uint32
	select {
	case firstPID = <-committing:
	case got := <-a:
		t.Fatalf("first registration ended before commit barrier: %+v", got)
	case <-ctx.Done():
		t.Fatal(ctx.Err())
	}
	b := run(second)
	for {
		var waiting bool
		err := observer.QueryRowContext(ctx, "SELECT $1 = ANY(pg_blocking_pids($2))", firstPID, secondPID).Scan(&waiting)
		if err != nil {
			t.Fatalf("waiting for second registration to block on first: %v", err)
		}
		if waiting {
			break
		}
		select {
		case got := <-b:
			t.Fatalf("second registration ended before first commit: %+v", got)
		case <-time.After(time.Millisecond):
		}
	}
	close(release)
	one, two := <-a, <-b
	if one.err != nil || two.err != nil || one.id == "" || one.id != two.id {
		t.Fatalf("concurrent registrations disagree: %+v %+v", one, two)
	}
	checkRegistration(t, observer, update.SenderID, one.id)
}

func TestPendingDeletionCannotBeReopened(t *testing.T) {
	ctx := t.Context()
	db := database(t, nil)
	svc := studentService(db)
	update := start()
	id := resolve(t, svc, update)
	if _, err := db.ExecContext(ctx, "UPDATE core.students SET deletion_requested_at=now() WHERE id=$1", id); err != nil {
		t.Fatal(err)
	}
	for _, isStart := range []bool{true, false} {
		update.IsStart = isStart
		if got, err := svc.ResolveStudent(ctx, update); got != "" || !errors.Is(err, entity.ErrNotFound) {
			t.Fatalf("pending deletion resolved to %q, err=%v", got, err)
		}
	}
	checkRegistration(t, db, update.SenderID, id)
	if profile, err := svc.GetContext(ctx, id); !reflect.DeepEqual(profile, entity.StudentContext{}) || !errors.Is(err, entity.ErrNotFound) {
		t.Fatalf("pending deletion returned %+v, err=%v", profile, err)
	}
}
