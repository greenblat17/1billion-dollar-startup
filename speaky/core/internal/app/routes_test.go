package app

import (
	"crypto/rand"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/health"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/httpserver"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
)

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
	health.Router(nil).ServeHTTP(w, httptest.NewRequest("GET", "/internal/core/v1/students/s1/context", nil))
	if w.Code != 404 {
		t.Fatalf("health port returned %d", w.Code)
	}
}

func TestAgentRoutesRejectDuplicateHeaders(t *testing.T) {
	token := rand.Text()
	router, err := NewDependencies(nil).NewAgentRoutes(token, time.Second)
	if err != nil {
		t.Fatal(err)
	}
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
			req := httptest.NewRequest(http.MethodGet, "/internal/core/v1/students/s1/context", nil)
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
