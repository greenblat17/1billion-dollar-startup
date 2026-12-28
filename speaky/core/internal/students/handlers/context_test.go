package handlers

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type failingService struct {
	StudentService
	err error
}

func (s failingService) GetContext(context.Context, entity.StudentID) (entity.StudentContext, error) {
	return entity.StudentContext{}, s.err
}

func TestContextFailureLogsOnlyTechnicalDetails(t *testing.T) {
	var logs bytes.Buffer
	cause := &json.UnmarshalTypeError{Value: "secret-data", Type: reflect.TypeFor[int]()}
	handler := New(failingService{err: fmt.Errorf("private query: %w", cause)}, time.Second)
	handler.logger = slog.New(slog.NewJSONHandler(&logs, nil))
	w := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set("X-Correlation-ID", "external-id")
	handler.GetStudentContext(w, req, "private-student", studentapi.GetStudentContextParams{
		XStudentID: "private-student", XCorrelationID: "external-id",
	})
	var body studentapi.Error
	if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	if w.Code != http.StatusServiceUnavailable || body.Error.Code != "SERVICE_UNAVAILABLE" || !body.Error.Retryable {
		t.Fatalf("unexpected failure response: %s", w.Body)
	}
	var record map[string]any
	if err := json.Unmarshal(logs.Bytes(), &record); err != nil {
		t.Fatal(err)
	}
	if body.RequestId == "" || record["request_id"] != body.RequestId || record["error_type"] != "*json.UnmarshalTypeError" {
		t.Fatalf("unexpected diagnostics: %s", &logs)
	}
	for _, private := range []string{"private query", "secret-data", "private-student", "external-id"} {
		if strings.Contains(logs.String(), private) {
			t.Errorf("log exposed %q", private)
		}
	}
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
			handler := New(failingService{err: tc.err}, time.Second)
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
