package handlers

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type StudentService interface {
	UpdateProfile(context.Context, entity.ProfileWrite) (entity.Profile, error)
	GetProfileOperationResult(context.Context, entity.StudentID, entity.OperationID) (entity.Profile, error)
	UpdateExecution(context.Context, entity.ExecutionCommand) error
	UpdateGoal(context.Context, entity.GoalWrite) (entity.Goal, error)
	GetOperationResult(context.Context, entity.StudentID, entity.OperationID) (entity.Goal, error)
	GetContext(context.Context, entity.StudentID) (entity.StudentContext, error)
}

type Handler struct {
	service StudentService
	timeout time.Duration
	logger  *slog.Logger
}

func New(service StudentService, timeout time.Duration) Handler {
	return Handler{service: service, timeout: timeout, logger: slog.Default()}
}

func ResponseHeaders(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		next.ServeHTTP(w, r)
	})
}

func Unauthenticated(w http.ResponseWriter, r *http.Request) {
	writeContextError(w, r, http.StatusUnauthorized, "UNAUTHENTICATED")
}

func InvalidRequest(w http.ResponseWriter, r *http.Request, _ error) {
	writeContextError(w, r, http.StatusBadRequest, "INVALID_REQUEST")
}

func writeContextError(w http.ResponseWriter, r *http.Request, status int, code string) string {
	var correlation string
	if values := r.Header.Values("X-Correlation-ID"); len(values) == 1 && values[0] != "" {
		correlation = values[0]
	} else {
		correlation = rand.Text()
	}
	body := studentapi.Error{RequestId: rand.Text(), CorrelationId: correlation}
	body.Error.Code = code
	body.Error.Message = strings.ToLower(strings.ReplaceAll(code, "_", " "))
	body.Error.Retryable = status >= 500
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
	return body.RequestId
}

func (h Handler) GetStudentContext(w http.ResponseWriter, r *http.Request, id studentapi.StudentPath, params studentapi.GetStudentContextParams) {
	if !validOwner(w, r, id, params.XStudentID, params.XCorrelationID) {
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	profile, err := h.service.GetContext(ctx, entity.StudentID(id))
	if err != nil {
		h.writeError(ctx, w, r, err)
		return
	}
	_ = json.NewEncoder(w).Encode(studentContextResponse(profile))
}

func (h Handler) writeError(ctx context.Context, w http.ResponseWriter, r *http.Request, err error) {
	switch {
	case errors.Is(err, entity.ErrConflict):
		writeContextError(w, r, http.StatusConflict, "IDEMPOTENCY_CONFLICT")
	case errors.Is(err, entity.ErrNotFound):
		writeContextError(w, r, http.StatusNotFound, "NOT_FOUND")
	case errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded):
		writeContextError(w, r, http.StatusGatewayTimeout, "UPSTREAM_TIMEOUT")
	case errors.Is(err, entity.ErrIdentityMismatch), errors.Is(err, entity.ErrForbidden):
		writeContextError(w, r, http.StatusForbidden, "FORBIDDEN")
	default:
		requestID := writeContextError(w, r, http.StatusServiceUnavailable, "SERVICE_UNAVAILABLE")
		for cause := errors.Unwrap(err); cause != nil; cause = errors.Unwrap(cause) {
			err = cause
		}
		h.logger.ErrorContext(ctx, "student operation failed",
			"request_id", requestID, "error_type", fmt.Sprintf("%T", err))
	}
}

func studentContextResponse(profile entity.StudentContext) studentapi.StudentContext {
	body := studentapi.StudentContext{
		StudentId:   string(profile.StudentID),
		CurrentCefr: (*studentapi.StudentContextCurrentCefr)(profile.CurrentCEFR),
	}
	if goal := profile.Goal; goal != nil {
		body.Goal = &struct {
			CategoryId   string `json:"category_id"`
			GoalId       string `json:"goal_id"`
			OriginalText string `json:"original_text"`
		}{
			CategoryId:   goal.CategoryID,
			GoalId:       goal.GoalID,
			OriginalText: goal.OriginalText,
		}
	}
	return body
}
