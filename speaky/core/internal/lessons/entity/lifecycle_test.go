package entity

import (
	"testing"
	"time"
)

func TestRecoveryKeepsFirstDeadline(t *testing.T) {
	now := time.Now().UTC()
	l := VoiceLesson{Type: "trial", Status: "in_progress", StartedAt: &now, ServerTime: now, Reservation: Reservation{Session: "s", Epoch: 1}, DispatchID: "d", ClientReady: true, AgentReady: true}
	signal := func(source string, epoch int64, value string) error {
		return l.Apply(VoiceOperation{Source: source, Epoch: epoch, Session: "s", Value: value})
	}
	if err := signal("agent", 1, "false"); err != nil || l.ClientReady || l.AgentReady || l.Command != "reset" || l.Epoch != 2 || !l.RecoveryDeadline.Equal(now.Add(time.Minute)) {
		t.Fatalf("first loss: %v %+v", err, l)
	}
	if err := signal("client", 1, "true"); err != Stale || l.ClientReady {
		t.Fatal("old client opened the barrier")
	}
	l.ServerTime = now.Add(59 * time.Second)
	if err := signal("client", 2, "false"); err != nil || !l.RecoveryDeadline.Equal(now.Add(time.Minute)) {
		t.Fatal("second loss extended recovery")
	}
	if err := signal("agent", l.Epoch, "true"); err != nil {
		t.Fatal(err)
	}
	l.ServerTime = now.Add(time.Minute)
	if err := signal("client", l.Epoch, "true"); err != NoResume || l.ClientReady {
		t.Fatal("late recovery")
	}
}

func TestVoiceOutcomeRequiresCompletionFacts(t *testing.T) {
	now := time.Now()
	l := VoiceLesson{StartedAt: &now}
	result := VoiceResult{Reason: "normal", EndStage: "farewell", RequiredCompleted: true}
	if l.Outcome(result) != "interrupted" {
		t.Fatal("undelivered farewell completed a lesson")
	}
	result.FarewellDelivered = true
	if l.Outcome(result) != "completed" {
		t.Fatal("missing natural completion")
	}
	result.Reason = "hard_cap"
	if l.Outcome(result) != "interrupted" {
		t.Fatal("hard cap treated as success")
	}
	result.Reason = "user_end"
	result.FarewellDelivered = false
	l.StopIntentID = "end"
	if l.Outcome(result) != "completed" {
		t.Fatal("End during farewell must not require playout")
	}
	result.RequiredCompleted = false
	if l.Outcome(result) != "ended_early" {
		t.Fatal("unfinished stages")
	}
}

func TestBoundLoginCanReadCompletionAfterLongCall(t *testing.T) {
	end := time.Now().UTC()
	start := end.Add(-20 * time.Minute)
	login := Login{AuthDate: start}
	l := VoiceLesson{Status: "ended_early", ServerTime: end.Add(59 * time.Second), StartedAt: &start, EndedAt: &end}
	if l.CheckLogin(login) != AuthExpired {
		t.Fatal("unbound credentials allowed after completion")
	}
	l.Bound = true
	if l.CheckLogin(login) != nil || l.Denial() != Terminated {
		t.Fatal("completion must be readable without reopening the lesson")
	}
	l.ServerTime = end.Add(time.Minute)
	if l.CheckLogin(login) != AuthExpired {
		t.Fatal("completion grace period expired")
	}
	l.ServerTime = end
	l.StartedAt = nil
	if l.CheckLogin(login) != AuthExpired {
		t.Fatal("cancelled preparation extended the login")
	}
}
