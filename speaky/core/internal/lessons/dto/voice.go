package dto

import (
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type TelegramUser struct {
	ID int64 `json:"id"`
}

type Prepare struct {
	RequestID string             `json:"request_id"`
	Student   students.StudentID `json:"student_id"`
	Lesson    entity.LessonID    `json:"lesson_id"`
	Type      string             `json:"type"`
	Intent    string             `json:"intent"`
	Epoch     int64              `json:"connection_epoch"`
}

type Reservation struct {
	RequestID    string                `json:"request_id"`
	Session      entity.VoiceSessionID `json:"voice_session_id"`
	Epoch        int64                 `json:"connection_epoch"`
	Conversation string                `json:"conversation_id"`
	Workflow     string                `json:"workflow_instance_id"`
	Room         string                `json:"room_name"`
	Participant  string                `json:"participant_identity"`
}

type Session struct {
	Session           entity.VoiceSessionID `json:"voice_session_id"`
	Lesson            entity.LessonID       `json:"lesson_id"`
	Conversation      string                `json:"conversation_id"`
	Epoch             int64                 `json:"connection_epoch"`
	AgentReady        *bool                 `json:"agent_ready"`
	Status            string                `json:"status"`
	TerminationReason *string               `json:"termination_reason"`
	Timer             *struct {
		ElapsedMS *int      `json:"elapsed_ms"`
		Running   *bool     `json:"running"`
		AsOf      time.Time `json:"as_of"`
	} `json:"timer"`
}

type Metadata struct {
	Session     entity.VoiceSessionID `json:"voice_session_id"`
	Epoch       int64                 `json:"connection_epoch"`
	Room        string                `json:"room_name"`
	Participant string                `json:"participant_identity"`
}

type Control struct {
	Operation string          `json:"operation_id"`
	Lesson    entity.LessonID `json:"lesson_id"`
	Epoch     int64           `json:"connection_epoch,omitempty"`
	Action    string          `json:"action,omitempty"`
	Deadline  *time.Time      `json:"recovery_deadline,omitempty"`
	Reason    string          `json:"reason,omitempty"`
}

type VoiceCommand struct {
	ID, Action string
	Student    students.StudentID
	Lesson     entity.LessonID
	entity.Reservation
	Deadline *time.Time
}

type CommandAck struct {
	Operation string `json:"operation_id"`
}
