package main

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestHealthLive(t *testing.T) {
	router := healthRouter(func(context.Context) error {
		t.Fatal("liveness queried readiness")
		return nil
	})
	response := httptest.NewRecorder()
	router.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/health/live", nil))

	assertHealth(t, response, http.StatusOK, `{"status":"ok"}`)
}

func TestHealthReady(t *testing.T) {
	var checkError error
	router := healthRouter(func(context.Context) error { return checkError })

	tests := []struct {
		name string
		err  error
		code int
		body string
	}{
		{"migration pending", errors.New("initial migration is pending"), http.StatusServiceUnavailable, `{"status":"not_ready"}`},
		{"migration applied", nil, http.StatusOK, `{"status":"ready"}`},
		{"database unavailable", errors.New("connection refused"), http.StatusServiceUnavailable, `{"status":"not_ready"}`},
		{"database timed out", context.DeadlineExceeded, http.StatusServiceUnavailable, `{"status":"not_ready"}`},
		{"database recovered", nil, http.StatusOK, `{"status":"ready"}`},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			checkError = tt.err
			response := httptest.NewRecorder()
			router.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/health/ready", nil))
			assertHealth(t, response, tt.code, tt.body)
		})
	}
}

func assertHealth(t *testing.T, response *httptest.ResponseRecorder, code int, body string) {
	t.Helper()
	if response.Code != code || strings.TrimSpace(response.Body.String()) != body {
		t.Fatalf("got HTTP %d %q, want HTTP %d %s", response.Code, response.Body.String(), code, body)
	}
	if contentType := response.Header().Get("Content-Type"); contentType != "application/json" {
		t.Fatalf("got Content-Type %q, want application/json", contentType)
	}
}
