package handlers

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type failingService struct{ err error }

func (s failingService) GetContext(context.Context, entity.StudentID) (entity.StudentContext, error) {
	return entity.StudentContext{}, s.err
}

func TestContextErrorResponses(t *testing.T) {
	for _, tc := range []struct {
		err    error
		status int
		code   string
		retry  bool
	}{
		{entity.ErrIdentityMismatch, http.StatusForbidden, "FORBIDDEN", false},
		{entity.ErrNotFound, http.StatusNotFound, "NOT_FOUND", false},
		{context.DeadlineExceeded, http.StatusGatewayTimeout, "UPSTREAM_TIMEOUT", true},
	} {
		t.Run(tc.code, func(t *testing.T) {
			handler := New(failingService{tc.err}, time.Second)
			w := httptest.NewRecorder()
			req := httptest.NewRequest(http.MethodGet, "/", nil)
			handler.GetStudentContext(w, req, "s1", studentapi.GetStudentContextParams{XStudentID: "s1", XCorrelationID: "trace"})
			var body studentapi.Error
			if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
				t.Fatal(err)
			}
			if w.Code != tc.status || body.Error.Code != tc.code || body.Error.Retryable != tc.retry {
				t.Fatalf("HTTP %d: %+v", w.Code, body)
			}
		})
	}
}
