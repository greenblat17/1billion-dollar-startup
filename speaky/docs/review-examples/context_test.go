package main

import (
	"context"
	"errors"
	"net/http/httptest"
	"testing"
)

func TestContext(t *testing.T) {
	for _, tc := range []struct {
		err    error
		status int
		body   string
	}{
		{nil, 200, `{"student_id":"s1"}`},
		{errors.New("offline"), 503, `{"code":"SERVICE_UNAVAILABLE","retryable":true}`},
		{context.DeadlineExceeded, 504, `{"code":"UPSTREAM_TIMEOUT","retryable":true}`},
	} {
		server := newContextServer(":0", func(_ context.Context, id string) error {
			if id != "s1" {
				t.Fatal(id)
			}
			return tc.err
		})
		w := httptest.NewRecorder()
		server.Handler.ServeHTTP(w, httptest.NewRequest("GET", "/students/s1/context", nil))
		if w.Code != tc.status || w.Body.String() != tc.body+"\n" || w.Header().Get("Content-Type") != "application/json" {
			t.Fatal(w.Code, w.Body)
		}
		t.Log(w.Code, w.Body.String())
	}
}
