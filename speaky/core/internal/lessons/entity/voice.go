package entity

import "time"

type VoiceError string

func (e VoiceError) Error() string { return string(e) }

const (
	AuthInvalid  VoiceError = "AUTH_INVALID"
	AuthExpired  VoiceError = "AUTH_EXPIRED"
	AccessDenied VoiceError = "ACCESS_DENIED"
	Missing      VoiceError = "LESSON_NOT_FOUND"
	TooEarly     VoiceError = "JOIN_TOO_EARLY"
	TooLate      VoiceError = "JOIN_WINDOW_EXPIRED"
	Active       VoiceError = "SESSION_ALREADY_ACTIVE"
	NoResume     VoiceError = "RESUME_UNAVAILABLE"
	Stale        VoiceError = "STALE_VOICE_SESSION"
	Ending       VoiceError = "LESSON_ENDING"
	Terminated   VoiceError = "LESSON_TERMINATED"
	KeyConflict  VoiceError = "IDEMPOTENCY_CONFLICT"
)

type Login struct {
	TelegramID  int64
	AuthDate    time.Time
	Fingerprint []byte
}

type VoiceSessionID string

type Reservation struct {
	Session                                   VoiceSessionID
	Epoch                                     int64
	Conversation, Workflow, Room, Participant string
}

type Attempt struct {
	RequestID, Intent string
	Epoch             int64
}

type Timer struct {
	ElapsedMS int
	Running   bool
	AsOf      time.Time
}

type VoiceLesson struct {
	ID                      LessonID
	Type, Status            string
	ScheduledAt, ServerTime time.Time
	DurationMinutes         int32
	StartedAt               *time.Time
	Revision                int64
	Reservation
	DispatchID, JoinRequestID    string
	ClientReady, AgentReady      bool
	RecoveryDeadline             *time.Time
	StopIntentID                 string
	StopAcceptedAt               time.Time
	Busy, Joined, Bound          bool
	Timer                        *Timer
	StartupDeadline, EndedAt     *time.Time
	Command, CommandID, ResultID string
	Result                       []byte
	DurationSeconds              int
}

func (l VoiceLesson) OpensAt() time.Time  { return l.ScheduledAt.Add(-5 * time.Minute) }
func (l VoiceLesson) ClosesAt() time.Time { return l.ScheduledAt.Add(15 * time.Minute) }

func (l VoiceLesson) CheckLogin(login Login) error {
	if login.AuthDate.After(l.ServerTime.Add(30 * time.Second)) {
		return AuthInvalid
	}
	if l.ServerTime.Sub(login.AuthDate) <= 15*time.Minute {
		return nil
	}
	if !l.Bound {
		return AuthExpired
	}
	if l.Status == "in_progress" {
		return nil
	}
	if l.Terminal() && l.StartedAt != nil && l.EndedAt != nil && l.ServerTime.Before(l.EndedAt.Add(time.Minute)) {
		return nil
	}
	return AuthExpired
}

func (l VoiceLesson) Denial() VoiceError {
	switch {
	case l.Status != "scheduled" && l.Status != "in_progress":
		return Terminated
	case l.StopIntentID != "":
		return Ending
	case l.Type != "trial":
		return AccessDenied
	case l.Busy:
		return Active
	case l.StartedAt == nil && l.ServerTime.Before(l.OpensAt()):
		return TooEarly
	case l.StartedAt == nil && l.ServerTime.After(l.ClosesAt()):
		return TooLate
	case l.RecoveryDeadline != nil && !l.ServerTime.Before(*l.RecoveryDeadline):
		return NoResume
	}
	return ""
}

func (l VoiceLesson) Availability() (intent string, reason VoiceError) {
	if denial := l.Denial(); denial != "" {
		return "", denial
	}
	if l.Session == "" && l.Status == "scheduled" {
		return "join", ""
	}
	if l.Session != "" && l.RecoveryDeadline != nil && !l.Joined {
		return "resume", ""
	}
	return "", Active
}

func (l VoiceLesson) Admit(intent string, previous Attempt) error {
	if previous.RequestID != "" && previous.Intent != intent {
		return KeyConflict
	}
	if denial := l.Denial(); denial != "" {
		return denial
	}
	if previous.RequestID != "" {
		if previous.Epoch == l.Epoch && previous.RequestID == l.JoinRequestID && l.Joined {
			return nil
		}
		if previous.Epoch != l.Epoch+1 {
			return Stale
		}
	}
	allowed, reason := l.Availability()
	if intent == "resume" && allowed != intent {
		return NoResume
	}
	if reason != "" {
		return reason
	}
	if allowed != intent {
		return Active
	}
	return nil
}
