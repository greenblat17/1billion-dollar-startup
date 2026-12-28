package entity

import (
	"encoding/json"
	"errors"

	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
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
	StudentID students.StudentID
	Payload   json.RawMessage
	Lookup    bool
}

type Reply struct {
	TurnID   AgentTurnID
	Messages []Output
}

type Output struct {
	ID         AgentMessageID
	Text       string
	WorkflowID string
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
	StudentID  students.StudentID
	TurnID     AgentTurnID
	DeliveryID DeliveryID
	MessageID  AgentMessageID
	WorkflowID string
	Result
}

var (
	ErrRetry           = errors.New("temporary Agent failure")
	ErrNotFound        = errors.New("Agent request not found")
	ErrRejected        = errors.New("Agent rejected request")
	ErrInvalidResponse = errors.New("invalid Agent response")
)
