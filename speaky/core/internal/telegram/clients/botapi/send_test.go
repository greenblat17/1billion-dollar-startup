package botapi

import (
	"context"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(req *http.Request) (*http.Response, error) { return f(req) }

func TestSendNeverReplays(t *testing.T) {
	for _, test := range []struct {
		name   string
		status int
		body   string
	}{
		{"redirect", 307, ""},
		{"another chat", 200, `{"ok":true,"result":{"message_id":51,"chat":{"id":6}}}`},
		{"missing message", 200, `{"ok":true}`},
		{"ambiguous failure", 502, `{"ok":false,"error_code":502}`},
	} {
		t.Run(test.name, func(t *testing.T) {
			calls := 0
			transport := roundTrip(func(req *http.Request) (*http.Response, error) {
				calls++
				if req.GetBody != nil || req.Method != "POST" {
					t.Fatal("replayable request")
				}
				return &http.Response{StatusCode: test.status, Header: http.Header{"Location": {"https://example.invalid/"}}, Body: io.NopCloser(strings.NewReader(test.body))}, nil
			})
			s, err := NewSender("1:fixture", "", time.Second, transport)
			if err != nil {
				t.Fatal(err)
			}
			if got := s.Send(context.Background(), entity.Delivery{ChatID: 5, Text: "text"}); got.Outcome != entity.Unknown || calls != 1 {
				t.Fatalf("result=%+v calls=%d", got, calls)
			}
		})
	}
}
