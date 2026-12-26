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

	"github.com/go-chi/chi/v5"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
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

type contextAPI struct {
	store   students.Store
	timeout time.Duration
}

func contextHandler(store students.Store, token string, timeout time.Duration) http.Handler {
	router := chi.NewRouter()
	router.Use(func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Content-Type", "application/json")
			w.Header().Set("Cache-Control", "no-store")
			auth := singleHeader(r.Header, "Authorization")
			if subtle.ConstantTimeCompare([]byte(auth), []byte("Bearer "+token)) != 1 {
				contextError(w, r, http.StatusUnauthorized, "UNAUTHENTICATED")
				return
			}
			next.ServeHTTP(w, r)
		})
	})
	return studentapi.HandlerWithOptions(contextAPI{store, timeout}, studentapi.ChiServerOptions{
		BaseRouter: router,
		ErrorHandlerFunc: func(w http.ResponseWriter, r *http.Request, _ error) {
			contextError(w, r, http.StatusBadRequest, "INVALID_REQUEST")
		},
	})
}

func contextError(w http.ResponseWriter, r *http.Request, status int, code string) {
	correlation := singleHeader(r.Header, "X-Correlation-ID")
	if correlation == "" {
		correlation = rand.Text()
	}
	body := studentapi.Error{RequestId: rand.Text(), CorrelationId: correlation}
	body.Error.Code = code
	body.Error.Message = strings.ToLower(strings.ReplaceAll(code, "_", " "))
	body.Error.Retryable = status >= 500
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
}

func (api contextAPI) GetStudentContext(w http.ResponseWriter, r *http.Request, id studentapi.StudentPath, params studentapi.GetStudentContextParams) {
	if params.XStudentID == "" || params.XCorrelationID == "" {
		contextError(w, r, http.StatusBadRequest, "INVALID_REQUEST")
		return
	}
	if params.XStudentID != id {
		contextError(w, r, http.StatusForbidden, "FORBIDDEN")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), api.timeout)
	defer cancel()
	profile, err := api.store.Context(ctx, students.StudentID(id))
	switch {
	case errors.Is(err, sql.ErrNoRows):
		contextError(w, r, http.StatusNotFound, "NOT_FOUND")
	case errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded):
		contextError(w, r, http.StatusGatewayTimeout, "UPSTREAM_TIMEOUT")
	case err != nil:
		contextError(w, r, http.StatusServiceUnavailable, "SERVICE_UNAVAILABLE")
	case string(profile.StudentID) != id:
		contextError(w, r, http.StatusForbidden, "FORBIDDEN")
	default:
		body := studentapi.StudentContext{StudentId: id, CurrentCefr: (*studentapi.StudentContextCurrentCefr)(profile.CurrentCEFR)}
		if g := profile.Goal; g != nil {
			body.Goal = &struct {
				CategoryId   string `json:"category_id"`
				GoalId       string `json:"goal_id"`
				OriginalText string `json:"original_text"`
			}{CategoryId: g.CategoryID, GoalId: g.GoalID, OriginalText: g.OriginalText}
		}
		_ = json.NewEncoder(w).Encode(body)
	}
}
