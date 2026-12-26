package handlers

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
)

type API struct {
	Lookup func(context.Context, string) error
}

func (api API) GetStudentContext(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	err := api.Lookup(r.Context(), id)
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
