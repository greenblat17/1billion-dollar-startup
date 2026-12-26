package main

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"crypto/tls"
	"database/sql"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students"
)

func contextServer(db *sql.DB, env func(string) string) (*http.Server, error) {
	addr, token := env("CORE_CONTEXT_ADDR"), env("AGENT_TO_CORE_TOKEN")
	cert, key := env("CORE_TLS_CERT_FILE"), env("CORE_TLS_KEY_FILE")
	limit := env("CORE_CONTEXT_TIMEOUT")
	if addr == "" && token == "" && cert == "" && key == "" && limit == "" {
		return nil, nil
	}
	timeout, err := time.ParseDuration(limit)
	if err != nil || timeout <= 0 || timeout > (1<<63-1)/2 {
		return nil, errors.New("invalid CORE_CONTEXT_TIMEOUT")
	}
	if addr == "" || token == "" || strings.ContainsAny(token, " \r\n\t") || cert == "" || key == "" {
		return nil, errors.New("invalid or incomplete Core context configuration")
	}
	pair, err := tls.LoadX509KeyPair(cert, key)
	if err != nil {
		return nil, errors.New("invalid Core TLS certificate or key")
	}
	return &http.Server{
		Addr:         addr,
		Handler:      contextHandler(students.Store{DB: db}, token, timeout),
		TLSConfig:    &tls.Config{Certificates: []tls.Certificate{pair}, MinVersion: tls.VersionTLS12},
		ReadTimeout:  timeout,
		WriteTimeout: 2 * timeout,
		IdleTimeout:  timeout,
	}, nil
}

func singleHeader(h http.Header, name string) string {
	values := h.Values(name)
	if len(values) != 1 {
		return ""
	}
	return values[0]
}

func contextHandler(store students.Store, token string, timeout time.Duration) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /internal/core/v1/students/{student_id}/context", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		correlation := singleHeader(r.Header, "X-Correlation-ID")
		fail := func(status int, code string) {
			if correlation == "" {
				correlation = rand.Text()
			}
			w.WriteHeader(status)
			_ = json.NewEncoder(w).Encode(map[string]any{
				"request_id": rand.Text(), "correlation_id": correlation,
				"error": map[string]any{"code": code, "message": strings.ToLower(strings.ReplaceAll(code, "_", " ")), "retryable": status >= 500},
			})
		}
		auth := singleHeader(r.Header, "Authorization")
		if subtle.ConstantTimeCompare([]byte(auth), []byte("Bearer "+token)) != 1 {
			fail(http.StatusUnauthorized, "UNAUTHENTICATED")
			return
		}
		id := singleHeader(r.Header, "X-Student-ID")
		if id == "" || correlation == "" {
			fail(http.StatusBadRequest, "INVALID_REQUEST")
			return
		}
		if id != r.PathValue("student_id") {
			fail(http.StatusForbidden, "FORBIDDEN")
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), timeout)
		defer cancel()
		profile, err := store.Context(ctx, students.StudentID(id))
		switch {
		case errors.Is(err, sql.ErrNoRows):
			fail(http.StatusNotFound, "NOT_FOUND")
		case errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded):
			fail(http.StatusGatewayTimeout, "UPSTREAM_TIMEOUT")
		case err != nil:
			fail(http.StatusServiceUnavailable, "SERVICE_UNAVAILABLE")
		case string(profile.StudentID) != id:
			fail(http.StatusForbidden, "FORBIDDEN")
		default:
			_ = json.NewEncoder(w).Encode(profile)
		}
	})
	return mux
}
