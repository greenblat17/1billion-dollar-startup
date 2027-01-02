package entity

import (
	"testing"
	"time"
)

func TestTrialAdmissionBoundaries(t *testing.T) {
	now := time.Now().UTC()
	l := VoiceLesson{Type: "trial", Status: "scheduled", ScheduledAt: now, ServerTime: now}
	for _, tc := range []struct {
		at     time.Time
		denial VoiceError
	}{
		{l.OpensAt().Add(-time.Nanosecond), TooEarly},
		{l.OpensAt(), ""},
		{l.ClosesAt(), ""},
		{l.ClosesAt().Add(time.Nanosecond), TooLate},
	} {
		l.ServerTime = tc.at
		if got := l.Denial(); got != tc.denial {
			t.Errorf("%v: got %q want %q", tc.at, got, tc.denial)
		}
	}
	l.ServerTime = now
	for _, delta := range []time.Duration{-15 * time.Minute, 30 * time.Second} {
		if err := l.CheckLogin(Login{AuthDate: now.Add(delta)}); err != nil {
			t.Errorf("valid login: %v", err)
		}
	}
	old := Login{AuthDate: now.Add(-16 * time.Minute)}
	l.Bound = true
	if l.CheckLogin(old) != AuthExpired {
		t.Fatal("old credentials before start")
	}
	l.Status = "in_progress"
	l.StartedAt = &now
	if err := l.CheckLogin(old); err != nil {
		t.Fatal(err)
	}
	l.Bound = false
	if l.CheckLogin(old) != AuthExpired {
		t.Fatal("unbound credentials")
	}
	l.RecoveryDeadline = &now
	if l.Denial() != NoResume {
		t.Fatal("expired recovery")
	}
}
