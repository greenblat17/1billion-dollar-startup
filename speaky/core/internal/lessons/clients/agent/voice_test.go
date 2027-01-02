package agent

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
)

func TestTimerRequiresCurrentPairAndFreshCheckpoint(t *testing.T) {
	for _, tc := range []struct {
		name      string
		age       time.Duration
		epoch     int
		wantTimer bool
	}{
		{"fresh", time.Second, 2, true},
		{"expired", 4 * time.Second, 2, false},
		{"future", -time.Minute, 2, false},
		{"stale epoch", time.Second, 1, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				_, _ = fmt.Fprintf(w, `{"voice_session_id":"s","lesson_id":"l","conversation_id":"c","connection_epoch":%d,"agent_ready":true,"status":"active","termination_reason":null,"timer":{"elapsed_ms":1260,"running":true,"as_of":"%s"}}`, tc.epoch, time.Now().UTC().Add(-tc.age).Format(time.RFC3339Nano))
			}))
			defer server.Close()
			client, err := New(server.URL, "test", server.Client().Transport)
			if err != nil {
				t.Fatal(err)
			}
			lesson := entity.VoiceLesson{ID: "l", Reservation: entity.Reservation{Session: "s", Epoch: 2, Conversation: "c"}}
			timer, err := client.Session(t.Context(), "student", lesson)
			if (timer != nil) != tc.wantTimer || (tc.epoch == 2 && err != nil) || (tc.epoch != 2 && err != entity.Stale) {
				t.Fatalf("timer=%v, error=%v", timer, err)
			}
		})
	}
}
