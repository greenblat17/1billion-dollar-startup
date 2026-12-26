package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"
)

func newContextServer(addr string, lookup func(context.Context, string) error) *http.Server {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /students/{id}/context", studentContextAPI{lookup}.GetStudentContext)
	return &http.Server{Addr: addr, Handler: mux, ReadHeaderTimeout: 5 * time.Second}
}

type studentContextAPI struct {
	lookup func(context.Context, string) error
}

func (api studentContextAPI) GetStudentContext(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	err := api.lookup(r.Context(), id)
	w.Header().Set("Content-Type", "application/json")
	switch {
	case errors.Is(err, context.DeadlineExceeded):
		writeContextError(w, 504, "UPSTREAM_TIMEOUT")
	case err != nil:
		writeContextError(w, 503, "SERVICE_UNAVAILABLE")
	default:
		_ = json.NewEncoder(w).Encode(map[string]string{"student_id": id})
	}
}

func writeContextError(w http.ResponseWriter, status int, code string) {
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]any{"code": code, "retryable": status >= 500})
}
