package api

import (
	"crypto/rand"
	"database/sql"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/health"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/httpserver"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/repository"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/service"
)

const contextPath = "/internal/core/v1/students/"

func TestPrivateContextConfiguration(t *testing.T) {
	config := map[string]string{}
	env := func(name string) string { return config[name] }
	if server, err := httpserver.NewPrivate(env, nil); err != nil || server != nil {
		t.Fatal("unexpected context listener")
	}
	config["AGENT_TO_CORE_TOKEN"] = rand.Text()
	if server, err := httpserver.NewPrivate(env, nil); err == nil || server != nil {
		t.Fatal("accepted incomplete TLS configuration")
	}
	w := httptest.NewRecorder()
	health.Router(nil).ServeHTTP(w, httptest.NewRequest("GET", contextPath+"s1/context", nil))
	if w.Code != 404 {
		t.Fatalf("health port returned %d", w.Code)
	}
}

func TestStudentContextHTTPS(t *testing.T) {
	dsn := os.Getenv("TG07_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("requires a migrated isolated PostgreSQL database via TG07_TEST_DATABASE_URL")
	}
	db, err := sql.Open("pgx", dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	svc := service.New(repository.NewPostgres(db))
	start := func(uid int64) string {
		id, err := svc.ResolveStudent(t.Context(), service.TelegramUpdate{VerifiedUserID: uid, SenderID: uid, IsStart: true})
		if err != nil {
			t.Fatal(err)
		}
		return string(id)
	}
	uid := time.Now().UnixNano()
	a, b := start(uid), start(uid+1)
	secret := rand.Text()
	token := "Bearer " + secret
	reader, err := sql.Open("pgx", dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = reader.Close() }()
	server := httptest.NewTLSServer(agentRoutes(service.New(repository.NewPostgres(reader)), secret, 5*time.Second))
	defer server.Close()
	get := func(path, owner, auth string, status int, want map[string]any) {
		t.Helper()
		req, err := http.NewRequestWithContext(t.Context(), "GET", server.URL+contextPath+path+"/context", nil)
		if err != nil {
			t.Fatal(err)
		}
		req.Close = true
		req.Header.Set("X-Correlation-ID", "trace-1")
		if owner != "" {
			req.Header.Set("X-Student-ID", owner)
		}
		if auth != "" {
			req.Header.Set("Authorization", auth)
		}
		resp, err := server.Client().Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer func() { _ = resp.Body.Close() }()
		var got map[string]any
		if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
			t.Fatal(err)
		}
		if status != 200 {
			requestID, ok := got["request_id"].(string)
			if !ok || requestID == "" {
				t.Fatal("missing error request_id")
			}
			delete(got, "request_id")
		}
		if resp.StatusCode != status || resp.Header.Get("Content-Type") != "application/json" || !reflect.DeepEqual(got, want) {
			t.Fatalf("HTTP %d %v, want %d %v", resp.StatusCode, got, status, want)
		}
		t.Logf("HTTP %d %v", status, got)
	}
	failure := func(code, message string, retry bool) map[string]any {
		return map[string]any{"correlation_id": "trace-1", "error": map[string]any{"code": code, "message": message, "retryable": retry}}
	}
	profile := func(id string, level, goal any) map[string]any {
		return map[string]any{"student_id": id, "current_cefr": level, "goal": goal}
	}
	get(a, a, token, 200, profile(a, nil, nil))
	setLevel := func(id, level string) {
		if _, err := db.Exec("UPDATE core.students SET current_cefr=$1 WHERE id=$2", level, id); err != nil {
			t.Fatal(err)
		}
	}
	setLevel(b, "B1")
	var goalID string
	if err := db.QueryRow("INSERT INTO core.learning_goals(student_id,category_id,original_text) VALUES ($1,'travel','Хочу говорить') RETURNING id", a).Scan(&goalID); err != nil {
		t.Fatal(err)
	}
	goal := map[string]any{"goal_id": goalID, "category_id": "travel", "original_text": "Хочу говорить"}
	get(a, a, token, 200, profile(a, nil, goal))
	get(b, b, token, 200, profile(b, "B1", nil))
	for _, auth := range []string{"", "Bearer invalid"} {
		get(a, a, auth, 401, failure("UNAUTHENTICATED", "unauthenticated", false))
	}
	get(a, b, token, 403, failure("FORBIDDEN", "forbidden", false))
	get(a, "", token, 400, failure("INVALID_REQUEST", "invalid request", false))
	get("absent", "absent", token, 404, failure("NOT_FOUND", "not found", false))
	get(a, a, token, 200, profile(a, nil, goal))
	setLevel(a, "A2")
	get(a, a, token, 200, profile(a, "A2", goal))
	get(b, b, token, 200, profile(b, "B1", nil))
	for id, level := range map[string]string{a: "A2", b: "B1"} {
		var got string
		var saved sql.NullString
		if err := db.QueryRow("SELECT s.current_cefr,g.id FROM core.students s LEFT JOIN core.learning_goals g ON s.id=g.student_id WHERE s.id=$1", id).Scan(&got, &saved); err != nil || got != level || saved.Valid != (id == a) || saved.Valid && saved.String != goalID {
			t.Fatalf("SQL mismatch %s %v %v", got, saved, err)
		}
	}
	if err := reader.Close(); err != nil {
		t.Fatal(err)
	}
	get(a, a, token, 503, failure("SERVICE_UNAVAILABLE", "service unavailable", true))
}

func TestAgentRoutesRejectDuplicateHeaders(t *testing.T) {
	token := rand.Text()
	router := agentRoutes(nil, token, time.Second)
	for _, tc := range []struct {
		header string
		status int
		code   string
	}{
		{"Authorization", http.StatusUnauthorized, "UNAUTHENTICATED"},
		{"X-Student-ID", http.StatusBadRequest, "INVALID_REQUEST"},
		{"X-Correlation-ID", http.StatusBadRequest, "INVALID_REQUEST"},
	} {
		t.Run(tc.header, func(t *testing.T) {
			req := httptest.NewRequest(http.MethodGet, contextPath+"s1/context", nil)
			req.Header.Set("Authorization", "Bearer "+token)
			req.Header.Set("X-Student-ID", "s1")
			req.Header.Set("X-Correlation-ID", "trace-1")
			req.Header.Add(tc.header, req.Header.Get(tc.header))
			w := httptest.NewRecorder()
			router.ServeHTTP(w, req)
			var body studentapi.Error
			if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
				t.Fatal(err)
			}
			if w.Code != tc.status || body.Error.Code != tc.code || body.Error.Retryable || body.RequestId == "" || w.Header().Get("Cache-Control") != "no-store" {
				t.Fatalf("HTTP %d: %+v", w.Code, body)
			}
			if body.CorrelationId == "" || (body.CorrelationId == "trace-1") != (tc.header != "X-Correlation-ID") {
				t.Fatalf("unexpected correlation ID %q", body.CorrelationId)
			}
		})
	}
}
