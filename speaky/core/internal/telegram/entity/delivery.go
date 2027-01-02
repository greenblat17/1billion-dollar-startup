package entity

import (
	"encoding/json"
	"errors"
	"time"
)

type DeliveryID string
type AgentMessageID string
type AgentTurnID string

type Dispatch struct {
	TurnID     TurnID     `json:"turn_id"`
	DeliveryID DeliveryID `json:"delivery_id,omitempty"`
}

type Request struct {
	RequestID string
	StudentID string
	Payload   json.RawMessage
	Lookup    bool
}

type Reply struct {
	TurnID   AgentTurnID
	Messages []Output
}

type Output struct {
	TrialLessonID string
	ID            AgentMessageID
	Text          string
	WorkflowID    string
}

type Outcome string

const (
	Accepted Outcome = "accepted"
	Failed   Outcome = "failed"
	Unknown  Outcome = "unknown"
)

type Result struct {
	Outcome    Outcome
	ExternalID string
}

type Receipt struct {
	RequestID  string
	StudentID  string
	TurnID     AgentTurnID
	DeliveryID DeliveryID
	MessageID  AgentMessageID
	WorkflowID string
	Result
}

var (
	ErrRunning         = errors.New("agent turn still running")
	ErrRetry           = errors.New("temporary Agent failure")
	ErrNotFound        = errors.New("agent request not found")
	ErrRejected        = errors.New("agent rejected request")
	ErrInvalidResponse = errors.New("invalid Agent response")
)

type Task struct {
	Dispatch
	JobID JobID
}

type Submission struct {
	Request
	Attempts int32
	Blocked  bool
}

type Delivery struct {
	TrialLessonID string
	Receipt
	BotID         BotID
	ChatID        ChatID
	Text          string
	PositionIndex int32
	ReservedUntil time.Time
	Attempts      int32
	Blocked       bool
}

func (d Delivery) IsNotice() bool { return d.MessageID == "" }

type ReceiptStatus string

const (
	Confirmed ReceiptStatus = "confirmed"
	Rejected  ReceiptStatus = "failed"
	Cancelled ReceiptStatus = "cancelled"
)

var ErrSuperseded = errors.New("dispatch superseded")
