package integration_test

import (
	"bytes"
	"crypto/rand"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
)

const trialOperations = "/internal/core/v1/trial-operations/"

func (a studentAPI) trialPath() string { return contextPath + a.id + "/trial" }

func (a studentAPI) trialRequest(t *testing.T) studentapi.TrialWrite {
	t.Helper()
	execution := claim(1, time.Now().Add(time.Hour))
	a.command(t, "register", execution, 200)
	return studentapi.TrialWrite{
		OperationId: rand.Text(), Execution: execution,
		StartsAt: time.Now().UTC().Add(48 * time.Hour).Truncate(time.Microsecond).Format(time.RFC3339Nano),
		Timezone: "Europe/Moscow", DurationMinutes: 20,
	}
}

func (a studentAPI) assertTrialRows(t *testing.T, want int) {
	t.Helper()
	var lessons, operations int
	must(t, a.db.QueryRowContext(t.Context(), `
        SELECT count(*), count(o.operation_id)
        FROM core.lessons l LEFT JOIN core.trial_operations o ON o.lesson_id=l.id
        WHERE l.student_id=$1 AND l.lesson_type='trial'`, a.id).Scan(&lessons, &operations))
	if lessons != want || operations != want {
		t.Fatalf("trials=%d operations=%d, expected %d each", lessons, operations, want)
	}
}

func assertTrialError(t *testing.T, body []byte, code string) {
	t.Helper()
	var failure studentapi.Error
	must(t, json.Unmarshal(body, &failure))
	if failure.Error.Code != code || failure.Error.Retryable || failure.CorrelationId != "trace" {
		t.Fatalf("expected %s, got %s", code, body)
	}
}

func TestTrialRecovery(t *testing.T) {
	a := newStudentAPI(t)
	cmd := a.trialRequest(t)
	a.save(t, goalWrite(cmd.Execution, "calls"))
	path := a.trialPath()
	a.call(t, path, nil, 404)
	a.call(t, trialOperations+cmd.OperationId, nil, 404)
	start, err := time.Parse(time.RFC3339Nano, cmd.StartsAt)
	must(t, err)
	cmd.StartsAt = start.In(time.FixedZone("MSK", 3*3600)).Format(time.RFC3339Nano)

	// Drop the HTTPS connection after Core commits and before the client receives any bytes.
	server := httptest.NewTLSServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
		a.routes.ServeHTTP(httptest.NewRecorder(), r)
		panic(http.ErrAbortHandler)
	}))
	defer server.Close()
	request := a.request(t, path, cmd)
	req, err := http.NewRequestWithContext(t.Context(), http.MethodPut, server.URL+path, request.Body)
	must(t, err)
	req.Header = request.Header
	if resp, err := server.Client().Do(req); err == nil {
		_ = resp.Body.Close()
		t.Fatal("expected loss of the response")
	}
	a.assertTrialRows(t, 1)
	var id string
	var stored time.Time
	must(t, a.db.QueryRowContext(t.Context(), `
        SELECT l.id,l.starts_at FROM core.lessons l JOIN core.students s ON s.id=l.student_id
        WHERE l.student_id=$1 AND s.current_cefr IS NULL AND l.status='scheduled'
        AND l.timezone='Europe/Moscow' AND l.duration_minutes=20`, a.id).Scan(&id, &stored))
	if id == "" || !stored.Equal(start) {
		t.Fatalf("wrong stored lesson %s %s", id, stored)
	}
	a.command(t, "release", cmd.Execution, 200)
	recovered := a.call(t, trialOperations+cmd.OperationId, nil, 200)
	replay := a.call(t, path, cmd, 200)
	var result studentapi.TrialSaved
	must(t, json.Unmarshal(replay, &result))
	want := studentapi.TrialLesson{LessonId: id, LessonType: "trial", Status: "scheduled", StartsAt: start, Timezone: cmd.Timezone, DurationMinutes: 20}
	if !bytes.Equal(recovered, replay) || result.OperationId != cmd.OperationId || result.StudentId != a.id || result.Status != "completed" || result.Lesson != want {
		t.Fatalf("recovery %s replay %s expected %+v", recovered, replay, want)
	}
	var current studentapi.CurrentTrial
	must(t, json.Unmarshal(a.call(t, path, nil, 200), &current))
	if current.StudentId != a.id || current.Lesson != want {
		t.Fatalf("current trial %+v", current)
	}
	changed := cmd
	changed.DurationMinutes++
	assertTrialError(t, a.call(t, path, changed, 409), "IDEMPOTENCY_CONFLICT")
	a.assertTrialRows(t, 1)
	if value[int](t, a.db, `SELECT count(DISTINCT scheduled_at) FROM core.river_job
        WHERE kind='lesson_reminder' AND args->>'lesson_id'=$1 AND scheduled_at IN ($2,$3)`,
		id, start.Add(-24*time.Hour), start.Add(-5*time.Minute)) != 2 {
		t.Fatal("missing reminder plans")
	}
	t.Logf("response lost, lookup and replay 200 after release, lesson=%s starts_at=%s trials=1 operations=1", id, stored.UTC().Format(time.RFC3339Nano))
}

func TestTrialConcurrentBookings(t *testing.T) {
	a := newStudentAPI(t)
	first := a.trialRequest(t)
	a.save(t, goalWrite(first.Execution, "calls"))
	second := first
	second.OperationId = rand.Text()
	second.StartsAt = time.Now().Add(time.Minute).UTC().Truncate(time.Microsecond).Format(time.RFC3339Nano)
	start := make(chan struct{})
	results := make(chan *httptest.ResponseRecorder, 2)
	for _, cmd := range []studentapi.TrialWrite{first, second} {
		req := a.request(t, a.trialPath(), cmd)
		go func() {
			<-start
			w := httptest.NewRecorder()
			a.routes.ServeHTTP(w, req)
			results <- w
		}()
	}
	close(start)
	ok, conflict := <-results, <-results
	if ok.Code == 409 {
		ok, conflict = conflict, ok
	}
	if ok.Code != 200 || conflict.Code != 409 {
		t.Fatalf("parallel booking returned %d and %d", ok.Code, conflict.Code)
	}
	assertTrialError(t, conflict.Body.Bytes(), "LESSON_CONFLICT")
	var saved studentapi.TrialSaved
	must(t, json.Unmarshal(ok.Body.Bytes(), &saved))
	winner, loser := first, second
	if saved.OperationId == second.OperationId {
		winner, loser = second, first
	}
	if saved.OperationId != winner.OperationId || saved.Lesson.StartsAt.Format(time.RFC3339Nano) != winner.StartsAt ||
		!bytes.Equal(ok.Body.Bytes(), a.call(t, trialOperations+winner.OperationId, nil, 200)) {
		t.Fatal("committed winner does not match request")
	}
	a.call(t, trialOperations+loser.OperationId, nil, 404)
	a.assertTrialRows(t, 1)
	t.Log("parallel PUTs: 200 and 409 LESSON_CONFLICT, loser lookup 404, trials=1 operations=1")
}

func TestTrialGuards(t *testing.T) {
	a := newStudentAPI(t)
	cmd := a.trialRequest(t)
	path := a.trialPath()
	assertTrialError(t, a.call(t, path, cmd, 422), "GOAL_REQUIRED")
	a.save(t, goalWrite(cmd.Execution, "calls"))
	invalid := cmd
	invalid.Timezone = "Local"
	assertTrialError(t, a.call(t, path, invalid, 422), "VALIDATION_ERROR")
	invalid.Timezone = "Invalid/Zone"
	assertTrialError(t, a.call(t, path, invalid, 422), "VALIDATION_ERROR")
	invalid.Timezone = "America/New_York"
	invalid.StartsAt = "2099-03-08T02:30:00-05:00"
	assertTrialError(t, a.call(t, path, invalid, 422), "VALIDATION_ERROR")
	invalid = cmd
	invalid.StartsAt = "2000-01-01T00:00:00Z"
	assertTrialError(t, a.call(t, path, invalid, 422), "VALIDATION_ERROR")
	invalid = cmd
	invalid.DurationMinutes = 0
	assertTrialError(t, a.call(t, path, invalid, 422), "VALIDATION_ERROR")
	invalid = cmd
	invalid.Execution.ExecutionEpoch++
	assertTrialError(t, a.call(t, path, invalid, 403), "FORBIDDEN")
	expired := time.Unix(1, 0).UTC()
	_, err := a.db.ExecContext(t.Context(), "UPDATE core.students SET lease_expires_at=$2 WHERE id=$1", a.id, expired)
	must(t, err)
	cmd.Execution.LeaseExpiresAt = expired.Format(time.RFC3339)
	assertTrialError(t, a.call(t, path, cmd, 403), "FORBIDDEN")
	a.assertTrialRows(t, 0)
	a.call(t, trialOperations+cmd.OperationId, nil, 404)
	t.Log("missing goal 422 GOAL_REQUIRED, invalid schedule 422, mismatched and expired execution 403, trials=0 operations=0")
}

func TestTrialEligibility(t *testing.T) {
	a := newStudentAPI(t)
	cmd := a.trialRequest(t)
	a.save(t, goalWrite(cmd.Execution, "calls"))
	path := a.trialPath()
	original := a.call(t, path, cmd, 200)
	untrusted := a
	untrusted.token = "bad"
	untrusted.call(t, path, cmd, 401)
	other := a
	other.id = string(resolve(t, studentService(a.db), start()))
	other.call(t, path, nil, 403)
	other.call(t, trialOperations+cmd.OperationId, nil, 403)
	other.call(t, other.trialPath(), cmd, 403)
	_, err := a.db.ExecContext(t.Context(), "UPDATE core.lessons SET status='interrupted' WHERE student_id=$1", a.id)
	must(t, err)
	a.call(t, path, nil, 404)
	replacement := cmd
	replacement.OperationId = rand.Text()
	replacement.StartsAt = time.Now().Add(time.Minute).UTC().Truncate(time.Microsecond).Format(time.RFC3339Nano)
	var saved studentapi.TrialSaved
	must(t, json.Unmarshal(a.call(t, path, replacement, 200), &saved))
	if value[int](t, a.db, `SELECT count(*) FROM core.river_job WHERE kind='lesson_reminder' AND args->>'lesson_id'=$1`, saved.Lesson.LessonId) != 0 {
		t.Fatal("elapsed reminders scheduled")
	}
	_, err = a.db.ExecContext(t.Context(), "UPDATE core.lessons SET status='interrupted', started_at=now() WHERE id=$1", saved.Lesson.LessonId)
	must(t, err)
	replacement.OperationId = rand.Text()
	assertTrialError(t, a.call(t, path, replacement, 409), "TRIAL_USED")
	if !bytes.Equal(original, a.call(t, path, cmd, 200)) {
		t.Fatal("replay rewrote original booking")
	}
	a.call(t, path, nil, 404)
	a.assertTrialRows(t, 2)
	t.Log("interrupted before start: rebooked; after start: 409 TRIAL_USED, no third trial")
}

func TestTrialRollback(t *testing.T) {
	a := newStudentAPI(t)
	cmd := a.trialRequest(t)
	a.save(t, goalWrite(cmd.Execution, "calls"))
	_, err := a.db.ExecContext(t.Context(), `ALTER TABLE core.trial_operations ADD CONSTRAINT reject_trial CHECK (operation_id <> 'rollback') NOT VALID`)
	must(t, err)
	t.Cleanup(func() {
		if _, err := a.db.Exec("ALTER TABLE core.trial_operations DROP CONSTRAINT reject_trial"); err != nil {
			t.Error(err)
		}
	})
	cmd.OperationId = "rollback"
	a.call(t, a.trialPath(), cmd, 503)
	a.call(t, trialOperations+cmd.OperationId, nil, 404)
	a.assertTrialRows(t, 0)
}
