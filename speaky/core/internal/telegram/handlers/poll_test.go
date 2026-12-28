package handlers_test

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/handlers"
)

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestPollRetriesOnlyUnacceptedUpdates(t *testing.T) {
	const private = `{"update_id":7,"message":{"message_id":12,"chat":{"type":"private","id":9},"from":{"id":9},"text":"hello"}}`
	const group = `{"update_id":8,"message":{"message_id":13,"chat":{"type":"group","id":10},"from":{"id":10},"text":"ignored"}}`
	var offsets []string
	transport := roundTrip(func(req *http.Request) (*http.Response, error) {
		offset := req.URL.Query().Get("offset")
		offsets = append(offsets, offset)
		result := group
		if offset == "0" {
			result = private + "," + group
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true,"result":[` + result + `]}`))}, nil
	})
	var accepted []entity.Update
	poller, err := handlers.NewPoller("42:test", time.Second, transport, func(_ context.Context, u entity.Update) error {
		accepted = append(accepted, u)
		if len(accepted) == 2 {
			return errors.New("temporary failure")
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if poller.Poll(t.Context()) == nil {
		t.Fatal("missing intake failure")
	}
	if err := poller.Poll(t.Context()); err != nil {
		t.Fatal(err)
	}
	want := []entity.Update{{BotID: 42, UpdateID: 7, ChatID: 9, SenderID: 9, MessageID: 12, Text: "hello"}, {BotID: 42, UpdateID: 8}, {BotID: 42, UpdateID: 8}}
	if !slices.Equal(offsets, []string{"0", "8"}) || !slices.Equal(accepted, want) {
		t.Fatalf("offsets %v, accepted %+v", offsets, accepted)
	}
}

type dbError struct{}

func (dbError) Error() string    { return "sensitive-row" }
func (dbError) SQLState() string { return "40001" }

func TestPollSafeDiagnostics(t *testing.T) {
	const token = "42:synthetic-token"
	const ok = `{"ok":true,"result":[{"update_id":1}]}`
	for _, tc := range []struct {
		name                    string
		status                  int
		body                    string
		transportErr, intakeErr error
		want                    string
		cause                   error
	}{
		{"transport", 0, "", errors.New("sensitive-row"), nil, "transport", nil},
		{"cancel", 0, "", context.Canceled, nil, "canceled", context.Canceled},
		{"status", 429, "sensitive-row", nil, nil, "429", nil},
		{"malformed", 200, "sensitive-row", nil, nil, "decode", nil},
		{"rejected", 200, `{"ok":false,"description":"sensitive-row"}`, nil, nil, "rejected", nil},
		{"deadline", 200, ok, nil, context.DeadlineExceeded, "deadline", context.DeadlineExceeded},
		{"database", 200, ok, nil, fmt.Errorf("query: %w", dbError{}), "40001", dbError{}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			transport := roundTrip(func(req *http.Request) (*http.Response, error) {
				if tc.transportErr != nil {
					return nil, tc.transportErr
				}
				return &http.Response{StatusCode: tc.status, Body: io.NopCloser(strings.NewReader(tc.body))}, nil
			})
			poller, err := handlers.NewPoller(token, time.Second, transport, func(context.Context, entity.Update) error { return tc.intakeErr })
			if err != nil {
				t.Fatal(err)
			}
			err = poller.Poll(t.Context())
			if err == nil || !strings.Contains(err.Error(), tc.want) || strings.Contains(err.Error(), "synthetic-token") || strings.Contains(err.Error(), "sensitive-row") {
				t.Fatalf("unsafe or unclassified error %v", err)
			}
			if tc.cause != nil && !errors.Is(err, tc.cause) {
				t.Errorf("missing cause for %v", err)
			}
		})
	}
}

func TestPollerRunStopsOnCancellation(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	requests := 0
	transport := roundTrip(func(req *http.Request) (*http.Response, error) {
		requests++
		cancel()
		return nil, req.Context().Err()
	})
	poller, err := handlers.NewPoller("42:test", time.Second, transport, func(context.Context, entity.Update) error {
		return errors.New("unexpected update")
	})
	if err != nil {
		t.Fatal(err)
	}
	if err := poller.Run(ctx); err != nil || requests != 1 {
		t.Fatalf("requests=%d, error=%v", requests, err)
	}
}
