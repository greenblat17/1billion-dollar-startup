package entity

import (
	"testing"
	"time"
)

func TestPlanBatch(t *testing.T) {
	start := time.Unix(1, 0)
	previous := Turn{ID: 42, Kind: Batch, OpenedAt: start, DueAt: start.Add(7 * time.Second)}
	for _, tc := range []struct {
		name     string
		previous *Turn
		elapsed  time.Duration
		extend   TurnID
		due      time.Duration
	}{
		{"first", nil, 0, 0, 2 * time.Second},
		{"after start", &Turn{ID: 1, Kind: Start, DueAt: previous.DueAt}, time.Second, 0, 3 * time.Second},
		{"extend", &previous, 5 * time.Second, 42, 7 * time.Second},
		{"cap", &previous, 7*time.Second - time.Microsecond, 42, 8 * time.Second},
		{"at deadline", &previous, 7 * time.Second, 0, 9 * time.Second},
		{"after deadline", &previous, 8 * time.Second, 0, 10 * time.Second},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got := PlanBatch(tc.previous, start.Add(tc.elapsed))
			opened := start.Add(tc.elapsed)
			if tc.extend != 0 {
				opened = tc.previous.OpenedAt
			}
			if got.Kind != Batch || !got.OpenedAt.Equal(opened) {
				t.Fatalf("unexpected batch identity: %+v", got)
			}
			if got.Extend != tc.extend || !got.DueAt.Equal(start.Add(tc.due)) {
				t.Fatalf("unexpected batch plan: %+v", got)
			}
		})
	}
}
