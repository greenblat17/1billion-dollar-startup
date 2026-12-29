package integration_test

import (
	"bytes"
	"crypto/rand"
	"database/sql"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
)

const operationPath = "/internal/core/v1/operations/"

type studentAPI struct {
	db        *sql.DB
	routes    http.Handler
	id, token string
}

func newStudentAPI(t *testing.T) studentAPI {
	t.Helper()
	db := database(t, nil)
	db.SetMaxOpenConns(4)
	deps := app.NewDependencies(db)
	token := rand.Text()
	routes, err := deps.NewAgentRoutes(token, 5*time.Second)
	must(t, err)
	return studentAPI{db: db, routes: routes, id: string(resolve(t, deps.Students, start())), token: token}
}

func (a studentAPI) request(t *testing.T, path string, body any) *http.Request {
	t.Helper()
	method := http.MethodGet
	var buf bytes.Buffer
	if body != nil {
		method = http.MethodPut
		must(t, json.NewEncoder(&buf).Encode(body))
	}
	req := httptest.NewRequestWithContext(t.Context(), method, path, &buf)
	req.Header.Set("Authorization", "Bearer "+a.token)
	req.Header.Set("X-Student-ID", a.id)
	req.Header.Set("X-Correlation-ID", "trace")
	req.Header.Set("Content-Type", "application/json")
	return req
}

func (a studentAPI) call(t *testing.T, path string, body any, status int) []byte {
	t.Helper()
	w := httptest.NewRecorder()
	a.routes.ServeHTTP(w, a.request(t, path, body))
	if w.Code != status {
		t.Fatalf("%s: got %d %s, want %d", path, w.Code, w.Body, status)
	}
	return w.Body.Bytes()
}

func (a studentAPI) contextGoal(t *testing.T) *studentapi.Goal {
	t.Helper()
	var result struct{ Goal *studentapi.Goal }
	must(t, json.Unmarshal(a.call(t, contextPath+a.id+"/context", nil, 200), &result))
	return result.Goal
}

func claim(epoch int64, deadline time.Time) studentapi.Execution {
	return studentapi.Execution{ExecutionId: rand.Text(), ExecutionEpoch: epoch, LeaseExpiresAt: deadline.UTC().Truncate(time.Microsecond).Format(time.RFC3339Nano)}
}

func (a studentAPI) command(t *testing.T, action studentapi.ExecutionWriteAction, execution studentapi.Execution, status int) studentapi.ExecutionWrite {
	t.Helper()
	cmd := studentapi.ExecutionWrite{OperationId: rand.Text(), Action: action, Execution: execution}
	path := contextPath + a.id + "/execution"
	response := a.call(t, path, cmd, status)
	if status == 200 {
		var ack studentapi.ExecutionAck
		must(t, json.Unmarshal(response, &ack))
		if ack.OperationId != cmd.OperationId || ack.StudentId != a.id || ack.Status != "completed" || !bytes.Equal(a.call(t, path, cmd, 200), response) {
			t.Fatal("incorrect execution ACK or replay")
		}
	}
	return cmd
}

func goalWrite(execution studentapi.Execution, text string) studentapi.GoalWrite {
	return studentapi.GoalWrite{OperationId: rand.Text(), Execution: execution, CategoryId: "work", OriginalText: text}
}

func (a studentAPI) save(t *testing.T, cmd studentapi.GoalWrite) studentapi.GoalSaved {
	t.Helper()
	var saved studentapi.GoalSaved
	must(t, json.Unmarshal(a.call(t, contextPath+a.id+"/goal", cmd, 200), &saved))
	if saved.OperationId != cmd.OperationId || saved.StudentId != a.id || saved.Status != "completed" || saved.Goal.GoalId == "" || saved.Goal.CategoryId != string(cmd.CategoryId) || saved.Goal.OriginalText != cmd.OriginalText {
		t.Fatalf("unexpected result %+v", saved)
	}
	return saved
}

func TestGoalHistory(t *testing.T) {
	a := newStudentAPI(t)
	if a.contextGoal(t) != nil {
		t.Fatal("unexpected initial goal")
	}
	exec := claim(1, time.Now().Add(time.Hour))
	a.command(t, "register", exec, 200)
	first := goalWrite(exec, "  Хочу говорить на работе!  ")
	g1 := a.save(t, first)
	if *a.contextGoal(t) != g1.Goal {
		t.Fatal("context did not return original words")
	}
	second := goalWrite(exec, "Хочу учиться за границей")
	second.CategoryId = "study"
	g2 := a.save(t, second)
	if g2.Goal.GoalId != g1.Goal.GoalId || a.save(t, first) != g1 {
		t.Fatal("lost stable goal ID or original result")
	}
	var old studentapi.GoalSaved
	must(t, json.Unmarshal(a.call(t, operationPath+first.OperationId, nil, 200), &old))
	if old != g1 || *a.contextGoal(t) != g2.Goal {
		t.Fatal("operation history differs or replay restored old goal")
	}
}

func TestConcurrentGoalWrites(t *testing.T) {
	a := newStudentAPI(t)
	exec := claim(1, time.Now().Add(time.Hour))
	a.command(t, "register", exec, 200)
	writes := []studentapi.GoalWrite{goalWrite(exec, "calls"), goalWrite(exec, "meetings")}
	results := make(chan *httptest.ResponseRecorder, 2)
	for _, cmd := range writes {
		req := a.request(t, contextPath+a.id+"/goal", cmd)
		go func() {
			w := httptest.NewRecorder()
			a.routes.ServeHTTP(w, req)
			results <- w
		}()
	}
	responses := map[string]studentapi.GoalSaved{}
	for range writes {
		w := <-results
		var result studentapi.GoalSaved
		must(t, json.Unmarshal(w.Body.Bytes(), &result))
		if w.Code != 200 {
			t.Fatalf("concurrent write: %d %s", w.Code, w.Body)
		}
		responses[result.OperationId] = result
	}
	current := *a.contextGoal(t)
	if value[int](t, a.db, "SELECT count(*) FROM core.learning_goals WHERE student_id=$1 AND active", a.id) != 1 {
		t.Fatal("expected one active goal")
	}
	if current != responses[writes[0].OperationId].Goal && current != responses[writes[1].OperationId].Goal {
		t.Fatal("invalid winning goal")
	}
	for _, cmd := range writes {
		saved := a.save(t, cmd)
		if saved != responses[cmd.OperationId] || saved.Goal.GoalId != current.GoalId || *a.contextGoal(t) != current {
			t.Fatal("concurrent write lost or replayed as a new effect")
		}
	}
}

func TestGoalAuthorizationAndRollback(t *testing.T) {
	a := newStudentAPI(t)
	path := contextPath + a.id + "/goal"
	exec := claim(1, time.Now().Add(time.Hour))
	cmd := goalWrite(exec, "original")
	a.call(t, path, cmd, 403)
	a.command(t, "register", exec, 200)
	saved := a.save(t, cmd)
	changed := goalWrite(exec, "changed")
	changed.CategoryId = "unknown"
	a.call(t, path, changed, 422)
	changed.CategoryId = "travel"
	missing := changed
	missing.Execution = studentapi.Execution{}
	a.call(t, path, missing, 400)
	untrusted := a
	untrusted.token = "bad"
	untrusted.call(t, path, changed, 401)
	untrusted.call(t, operationPath+cmd.OperationId, nil, 401)
	untrusted.command(t, "release", exec, 401)
	other := a
	other.id = string(resolve(t, studentService(a.db), start()))
	other.call(t, path, changed, 403)
	other.call(t, operationPath+cmd.OperationId, nil, 403)
	other.call(t, contextPath+other.id+"/goal", cmd, 403)
	conflict := cmd
	conflict.OriginalText += " "
	var failure studentapi.Error
	must(t, json.Unmarshal(a.call(t, path, conflict, 409), &failure))
	if failure.Error.Code != "IDEMPOTENCY_CONFLICT" {
		t.Fatal("incorrect conflict")
	}
	if *a.contextGoal(t) != saved.Goal {
		t.Fatal("failed authorization or conflict changed goal")
	}

	_, err := a.db.ExecContext(t.Context(), "ALTER TABLE core.goal_operations ADD CONSTRAINT test_reject_result CHECK (operation_id <> 'test-rollback') NOT VALID")
	must(t, err)
	t.Cleanup(func() {
		_, err := a.db.Exec("ALTER TABLE core.goal_operations DROP CONSTRAINT test_reject_result")
		if err != nil {
			t.Error(err)
		}
	})
	changed.OperationId = "test-rollback"
	a.call(t, path, changed, 503)
	a.call(t, operationPath+changed.OperationId, nil, 404)
	if *a.contextGoal(t) != saved.Goal {
		t.Fatal("failed result insert committed a goal")
	}
}

func TestExpiredGoalLease(t *testing.T) {
	a := newStudentAPI(t)
	exec := claim(1, time.Now().Add(time.Hour))
	a.command(t, "register", exec, 200)
	cmd := goalWrite(exec, "original")
	saved := a.save(t, cmd)
	newer := a.save(t, goalWrite(exec, "refinement"))
	expired := time.Date(2000, 1, 1, 0, 0, 0, 0, time.UTC)
	_, err := a.db.ExecContext(t.Context(), "UPDATE core.students SET lease_expires_at=$2 WHERE id=$1", a.id, expired)
	must(t, err)
	exec.LeaseExpiresAt = expired.Format(time.RFC3339)
	a.call(t, contextPath+a.id+"/goal", goalWrite(exec, "denied"), 403)
	cmd.Execution = exec
	if a.save(t, cmd) != saved || *a.contextGoal(t) != newer.Goal {
		t.Fatal("expired write or replay changed goal")
	}
	exec.LeaseExpiresAt = time.Now().UTC().Add(time.Hour).Truncate(time.Microsecond).Format(time.RFC3339Nano)
	a.command(t, "renew", exec, 403)
}

func TestExecutionLifecycle(t *testing.T) {
	a := newStudentAPI(t)
	path := contextPath + a.id
	now := time.Now().UTC().Truncate(time.Microsecond)
	first := claim(1, now.Add(time.Hour))
	register := a.command(t, "register", first, 200)
	renewed := first
	renewed.LeaseExpiresAt = now.Add(2 * time.Hour).Format(time.RFC3339Nano)
	a.command(t, "renew", renewed, 200)
	wrongID := claim(1, now.Add(3*time.Hour))
	a.command(t, "renew", wrongID, 403)
	a.command(t, "release", wrongID, 403)
	a.call(t, path+"/goal", goalWrite(wrongID, "wrong id"), 403)
	a.call(t, path+"/goal", goalWrite(first, "stale deadline"), 403)
	a.save(t, goalWrite(renewed, "renewed"))
	second := claim(2, now.Add(time.Hour))
	secondRegister := a.command(t, "register", second, 200)
	a.command(t, "release", renewed, 200)
	a.command(t, "renew", renewed, 403)
	a.command(t, "register", first, 403)
	a.call(t, path+"/execution", register, 200)
	register.Action = "release"
	a.call(t, path+"/execution", register, 409)
	a.call(t, path+"/goal", goalWrite(renewed, "stale generation"), 403)
	saved := a.save(t, goalWrite(second, "new generation"))
	a.command(t, "release", second, 200)
	a.call(t, path+"/execution", secondRegister, 200)
	a.call(t, path+"/goal", goalWrite(second, "released"), 403)
	late := second
	late.LeaseExpiresAt = now.Add(4 * time.Hour).Format(time.RFC3339Nano)
	a.command(t, "renew", late, 403)
	third := claim(3, now.Add(3*time.Hour))
	a.command(t, "release", third, 200)
	a.command(t, "register", third, 403)
	a.command(t, "renew", third, 403)
	a.call(t, path+"/goal", goalWrite(third, "revoked"), 403)
	var id string
	var epoch int64
	var expired bool
	must(t, a.db.QueryRowContext(t.Context(), "SELECT execution_id, execution_epoch, lease_expires_at<=clock_timestamp() FROM core.students WHERE id=$1", a.id).Scan(&id, &epoch, &expired))
	if id != third.ExecutionId || epoch != 3 || !expired || *a.contextGoal(t) != saved.Goal {
		t.Fatal("release lost highest epoch or changed goal")
	}
}
