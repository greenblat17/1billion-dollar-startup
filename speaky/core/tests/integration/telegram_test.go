package integration_test

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/riverqueue/river"
	"github.com/riverqueue/river/rivertype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/handlers"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/service"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/worker"
)

func must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func value[T any](t *testing.T, db *sql.DB, query string, args ...any) T {
	t.Helper()
	var got T
	must(t, db.QueryRowContext(t.Context(), query, args...).Scan(&got))
	return got
}

func telegramService(t *testing.T, db *sql.DB, now func() time.Time) *service.Service {
	t.Helper()
	s, err := app.NewDependencies(db).NewTelegramService(now)
	must(t, err)
	return s
}

func message(uid, id int64, body string) entity.Update {
	return entity.Update{
		BotID:     entity.BotID(uid),
		ChatID:    entity.ChatID(uid),
		SenderID:  entity.SenderID(uid),
		UpdateID:  entity.UpdateID(id),
		MessageID: entity.MessageID(id + 100),
		Text:      body,
	}
}

type botAPI struct {
	t       *testing.T
	updates []entity.Update
	offsets []int64
	status  int
	replay  bool
}

func (b *botAPI) RoundTrip(req *http.Request) (*http.Response, error) {
	if req.URL.Scheme != "https" || req.URL.Host != "api.telegram.org" || !strings.HasSuffix(req.URL.Path, "/getUpdates") || req.URL.Query().Get("timeout") != "5" {
		return nil, errors.New("unexpected request")
	}
	offset, err := strconv.ParseInt(req.URL.Query().Get("offset"), 10, 64)
	if err != nil {
		return nil, err
	}
	b.offsets = append(b.offsets, offset)
	var result []string
	for _, u := range b.updates {
		if b.replay || int64(u.UpdateID) >= offset {
			result = append(result, fmt.Sprintf(`{"update_id":%d,"message":{"chat":{"type":"private","id":%d},"from":{"id":%d},"message_id":%d,"text":%q}}`, u.UpdateID, u.ChatID, u.SenderID, u.MessageID, u.Text))
		}
	}
	body := `{"ok":true,"result":[` + strings.Join(result, ",") + `]}`
	return &http.Response{StatusCode: b.status, Body: io.NopCloser(strings.NewReader(body))}, nil
}

func (b *botAPI) poller(s *service.Service) *handlers.Poller {
	p, err := handlers.NewPoller(fmt.Sprintf("%d:fixture", b.updates[0].BotID), 5*time.Second, b, s.Accept)
	must(b.t, err)
	return p
}

func TestTelegramCommitAndOffset(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	uid := start().SenderID
	first := message(uid, 21, "/start")
	second := message(uid, 22, "hello")
	third := message(uid, 23, "world")
	b := &botAPI{t: t, updates: []entity.Update{first, second, third}, status: 200}
	observer := database(t, nil)
	const countJobs = "SELECT count(*) FROM core.river_job WHERE kind='telegram_freeze'"
	baseline := value[int](t, observer, countJobs)
	arrived, release := make(chan struct{}), make(chan struct{})
	commits := 0
	db := database(t, beforeCommit(func(ctx context.Context, c *pgx.Conn) {
		commits++
		if commits == 2 {
			close(arrived)
			select {
			case <-release:
			case <-ctx.Done():
			}
			if err := c.Close(ctx); err != nil {
				t.Error(err)
			}
		}
	}))
	p := b.poller(telegramService(t, db, time.Now))
	done := make(chan error, 1)
	go func() { done <- p.Poll(ctx) }()
	select {
	case <-arrived:
	case err := <-done:
		t.Fatalf("before barrier: %v", err)
	case <-ctx.Done():
		t.Fatal(ctx.Err())
	}
	check := func(sources, jobs int) {
		t.Helper()
		n := value[int](t, observer, "SELECT count(*) FROM core.telegram_updates WHERE bot_id=$1", uid)
		j := value[int](t, observer, `SELECT count(*) FROM core.river_job j JOIN core.telegram_turns r ON (j.args->>'turn_id')::bigint=r.id JOIN core.students s ON r.student_id=s.id WHERE s.telegram_user_id=$1`, uid)
		if delta := value[int](t, observer, countJobs) - baseline; delta != jobs {
			t.Fatalf("independent River job count=%d, want %d", delta, jobs)
		}
		if n != sources || j != jobs {
			t.Fatalf("sources=%d jobs=%d, want %d/%d", n, j, sources, jobs)
		}
	}
	check(1, 1)
	if !slices.Equal(b.offsets, []int64{0}) {
		t.Fatal(b.offsets)
	}
	close(release)
	if err := <-done; err == nil {
		t.Fatal("commit should fail")
	}
	check(1, 1)
	must(t, p.Poll(ctx))
	must(t, p.Poll(ctx))
	if !slices.Equal(b.offsets, []int64{0, 22, 24}) {
		t.Fatal(b.offsets)
	}
	check(3, 2)
	live := telegramService(t, observer, time.Now)
	must(t, b.poller(live).Poll(ctx))
	check(3, 2)
	duplicate := message(uid, 24, "/start")
	holding, finish := make(chan uint32, 1), make(chan struct{})
	other := telegramService(t, database(t, beforeCommit(func(ctx context.Context, c *pgx.Conn) {
		holding <- c.PgConn().PID()
		select {
		case <-finish:
		case <-ctx.Done():
		}
	})), time.Now)
	pid := value[int](t, db, "SELECT pg_backend_pid()")
	follower := telegramService(t, db, time.Now)
	go func() { done <- other.Accept(ctx, duplicate) }()
	select {
	case owner := <-holding:
		go func() { done <- follower.Accept(ctx, duplicate) }()
		waitUntil(t, func() bool { return value[bool](t, observer, "SELECT $1 = ANY(pg_blocking_pids($2))", owner, pid) })
		check(3, 2)
		close(finish)
	case <-ctx.Done():
		t.Fatal(ctx.Err())
	}
	must(t, <-done)
	must(t, <-done)
	check(4, 3)
	if got := value[string](t, observer, "SELECT string_agg(update_id||'/'||message_id,',' ORDER BY seq) FROM core.telegram_updates WHERE bot_id=$1", uid); got != "21/121,22/122,23/123,24/124" {
		t.Fatal(got)
	}
	b.status = 401
	b.updates = []entity.Update{message(uid, 25, "/start")}
	if err := b.poller(live).Poll(ctx); err == nil || strings.Contains(err.Error(), "fixture") {
		t.Fatal("untrusted response or secret leak")
	}
	check(4, 3)
	t.Log("offsets 0,22,24; replay and concurrent duplicate: four sources and three jobs")
}

func requireDeletionCancellation(t *testing.T, err error) {
	t.Helper()
	var cancel *rivertype.JobCancelError
	if !errors.As(err, &cancel) || !errors.Is(cancel, service.ErrDeleting) {
		t.Fatalf("expected River cancellation for pending deletion, got %v", err)
	}
}

func freeze(ctx context.Context, s *service.Service, db *sql.DB, uid, id int64) error {
	var job river.Job[worker.FreezeArgs]
	job.JobRow = &rivertype.JobRow{}
	err := db.QueryRowContext(ctx, `SELECT r.id,r.job_id FROM core.telegram_turns r JOIN core.telegram_updates u ON r.id=u.turn_id WHERE u.bot_id=$1 AND u.update_id=$2`, uid, id).Scan(&job.Args.TurnID, &job.ID)
	if err != nil {
		return fmt.Errorf("load freeze job: %w", err)
	}
	return worker.NewFreeze(s).Work(ctx, &job)
}

func frozen(t *testing.T, s *service.Service, db *sql.DB, uid int64) []dto.Turn {
	t.Helper()
	id := value[string](t, db, "SELECT id FROM core.students WHERE telegram_user_id=$1", uid)
	payloads, err := s.Frozen(t.Context(), students.StudentID(id))
	must(t, err)
	out := make([]dto.Turn, len(payloads))
	seen := map[string]bool{}
	for i, p := range payloads {
		must(t, json.Unmarshal(p, &out[i]))
		r := out[i]
		if r.StudentID != id || r.RequestID == "" || seen[r.RequestID] {
			t.Fatal("invalid turn identity")
		}
		seen[r.RequestID] = true
	}
	return out
}

func TestTelegramRouting(t *testing.T) {
	db := database(t, nil)
	now := time.Now()
	s := telegramService(t, db, func() time.Time { return now })
	uid := start().SenderID
	forged := message(uid, 1, "/start")
	forged.SenderID++
	b := &botAPI{t: t, status: 200, updates: []entity.Update{forged, message(uid, 2, "unknown")}}
	p := b.poller(s)
	must(t, p.Poll(t.Context()))
	checkRegistration(t, db, uid, "")
	checkReceipt(t, db, uid, 2)
	if value[int](t, db, "SELECT count(turn_id) FROM core.telegram_updates WHERE bot_id=$1", uid) != 0 {
		t.Fatal("unexpected turn")
	}
	b.updates = []entity.Update{message(uid, 3, "/start"), message(uid, 4, "Hello")}
	must(t, p.Poll(t.Context()))
	student := value[string](t, db, "UPDATE core.students SET current_cefr='B1' WHERE telegram_user_id=$1 RETURNING id", uid)
	replay := &botAPI{t: t, status: 200, updates: []entity.Update{message(uid, 2, "unknown")}}
	must(t, replay.poller(s).Poll(t.Context()))
	checkReceipt(t, db, uid, 2)
	b.updates = []entity.Update{message(uid, 5, "/start")}
	must(t, p.Poll(t.Context()))
	if value[string](t, db, "SELECT current_cefr FROM core.students WHERE id=$1", student) != "B1" {
		t.Fatal("profile reset")
	}
	now = now.Add(2 * time.Second)
	for _, id := range []int64{3, 4, 5} {
		must(t, freeze(t.Context(), s, db, uid, id))
	}
	turns := frozen(t, s, db, uid)
	if len(turns) != 3 || turns[0].Input.Type != "start" || turns[0].Input.UpdateID != "3" || turns[0].Input.MessageID != "103" || turns[2].Input.Type != "start" || turns[2].Input.UpdateID != "5" || turns[1].Input.Type != "batch" || !slices.Equal(turns[1].Input.Messages, []dto.Message{{UpdateID: "4", MessageID: "104", Text: "Hello"}}) {
		t.Fatal(turns)
	}
}

func TestFreezeQueryErrorReturnsToCaller(t *testing.T) {
	db := database(t, nil)
	must(t, db.Close())
	done := make(chan error, 1)
	go func() { defer close(done); done <- freeze(t.Context(), nil, db, 1, 1) }()
	if err, ok := <-done; !ok || err == nil {
		t.Fatal("expected query error from goroutine")
	}
}

func TestFrozenMissingStudent(t *testing.T) {
	db := database(t, nil)
	turns, err := telegramService(t, db, time.Now).Frozen(t.Context(), "00000000-0000-0000-0000-000000000000")
	must(t, err)
	if len(turns) != 0 {
		t.Fatal("missing student has turns")
	}
}
