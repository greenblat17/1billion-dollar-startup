package entity

import (
	"crypto/rand"
	"time"
)

type VoiceOperation struct {
	Source, Key string
	Session     VoiceSessionID
	Epoch       int64
	Value       string
}

type VoiceResult struct {
	ID                                   string
	Session                              VoiceSessionID
	Conversation, Reason, EndStage       string
	RequiredCompleted, FarewellDelivered bool
	Duration                             int
	Payload                              []byte
}

func (l VoiceLesson) Terminal() bool {
	return l.Status != "scheduled" && l.Status != "in_progress"
}

func (l *VoiceLesson) Apply(op VoiceOperation) error {
	if denial := l.Denial(); denial != "" {
		return denial
	}
	if l.Session != op.Session || l.Epoch != op.Epoch || l.DispatchID == "" {
		return Stale
	}
	if l.StartedAt == nil && (l.StartupDeadline == nil || !l.ServerTime.Before(*l.StartupDeadline)) {
		return Stale
	}
	if op.Source == "start" {
		if l.StartedAt != nil || l.Conversation != op.Value || !l.ClientReady || !l.AgentReady {
			return Stale
		}
		l.StartedAt = new(l.ServerTime)
		l.Status = "in_progress"
		l.RecoveryDeadline = nil
		l.Command, l.CommandID = "", ""
		return nil
	}
	if op.Value == "false" {
		l.ClientReady, l.AgentReady = false, false
		l.Epoch++
		if l.RecoveryDeadline == nil {
			l.RecoveryDeadline = new(l.ServerTime.Add(time.Minute))
		}
		l.Command, l.CommandID = "reset", rand.Text()
		return nil
	}
	if op.Source == "client" {
		l.ClientReady = true
	} else {
		l.AgentReady = true
	}
	if l.ClientReady && l.AgentReady {
		if l.StartedAt == nil {
			l.Command = "permit_start"
		} else if l.RecoveryDeadline != nil {
			l.Command = "permit_resume"
			l.RecoveryDeadline = nil
		} else {
			return nil
		}
		l.CommandID = rand.Text()
	}
	return nil
}

func (l *VoiceLesson) Stop() {
	l.StopIntentID = rand.Text()
	l.StopAcceptedAt = l.ServerTime
	l.ClientReady, l.AgentReady = false, false
	if l.Session == "" {
		l.Status = "cancelled"
		l.EndedAt = new(l.ServerTime)
		return
	}
	l.Command, l.CommandID = "user_end", l.StopIntentID
}

func (l VoiceLesson) Outcome(r VoiceResult) string {
	switch {
	case l.StartedAt == nil:
		if l.StopIntentID != "" {
			return "cancelled"
		}
	case l.StopIntentID != "":
		if r.RequiredCompleted && r.EndStage == "farewell" {
			return "completed"
		}
		return "ended_early"
	case r.Reason == "normal" && r.RequiredCompleted && r.FarewellDelivered:
		return "completed"
	}
	return "interrupted"
}
