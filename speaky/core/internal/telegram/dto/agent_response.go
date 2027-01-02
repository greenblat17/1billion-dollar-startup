package dto

import (
	"encoding/json"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type TurnResponse struct {
	RequestID string             `json:"request_id"`
	StudentID string             `json:"student_id"`
	TurnID    entity.AgentTurnID `json:"turn_id"`
	Status    string             `json:"status"`
	Messages  []struct {
		ID   entity.AgentMessageID `json:"message_id"`
		Text string                `json:"text"`
	} `json:"messages"`
	TrialLessonID *string         `json:"trial_lesson_id"`
	Workflow      json.RawMessage `json:"workflow_instance_id"`
	Final         json.RawMessage `json:"final_message_id"`
}

func (r TurnResponse) Reply(req entity.Request, running bool) (entity.Reply, error) {
	var reply entity.Reply
	if r.StudentID != req.StudentID || r.RequestID != req.RequestID {
		return reply, entity.ErrInvalidResponse
	}
	if running && r.Status == "running" && r.TurnID == "" && r.Messages == nil && r.Workflow == nil && r.Final == nil && r.TrialLessonID == nil {
		return reply, entity.ErrRunning
	}
	var workflow *string
	var final *entity.AgentMessageID
	if r.TrialLessonID != nil && (*r.TrialLessonID == "" || r.Final == nil) {
		return reply, entity.ErrInvalidResponse
	}
	if running || r.Status != "completed" || r.TurnID == "" || len(r.Messages) == 0 ||
		json.Unmarshal(r.Workflow, &workflow) != nil || json.Unmarshal(r.Final, &final) != nil ||
		(workflow == nil) != (final == nil) || workflow != nil && *workflow == "" {
		return reply, entity.ErrInvalidResponse
	}
	seen := make(map[entity.AgentMessageID]bool)
	for _, m := range r.Messages {
		if m.ID == "" || m.Text == "" || seen[m.ID] {
			return entity.Reply{}, entity.ErrInvalidResponse
		}
		seen[m.ID] = true
		out := entity.Output{ID: m.ID, Text: m.Text}
		if final != nil && *final == m.ID {
			out.WorkflowID = *workflow
			if r.TrialLessonID != nil {
				out.TrialLessonID = *r.TrialLessonID
			}
		}
		reply.Messages = append(reply.Messages, out)
	}
	if (final != nil && !seen[*final]) || (r.TrialLessonID != nil && final == nil) {
		return entity.Reply{}, entity.ErrInvalidResponse
	}
	reply.TurnID = r.TurnID
	return reply, nil
}

type DeliveryAck struct {
	RequestID  string                 `json:"request_id"`
	StudentID  string                 `json:"student_id"`
	TurnID     entity.AgentTurnID     `json:"turn_id"`
	DeliveryID entity.DeliveryID      `json:"delivery_id"`
	MessageID  entity.AgentMessageID  `json:"message_id"`
	Outcome    entity.Outcome         `json:"outcome"`
	ExternalID *string                `json:"external_message_id"`
	WorkflowID *string                `json:"workflow_instance_id"`
	FinalID    *entity.AgentMessageID `json:"final_message_id"`
}

func Ack(r entity.Receipt) DeliveryAck {
	a := DeliveryAck{RequestID: r.RequestID, StudentID: r.StudentID, TurnID: r.TurnID, DeliveryID: r.DeliveryID, MessageID: r.MessageID, Outcome: r.Outcome}
	if r.WorkflowID != "" {
		a.WorkflowID = &r.WorkflowID
		a.FinalID = &r.MessageID
	}
	if r.Outcome == entity.Accepted {
		a.ExternalID = &r.ExternalID
	}
	return a
}

type AckResponse struct {
	DeliveryID entity.DeliveryID     `json:"delivery_id"`
	MessageID  entity.AgentMessageID `json:"message_id"`
	Status     string                `json:"status"`
}

type AgentErrorResponse struct {
	RequestID     string `json:"request_id"`
	CorrelationID string `json:"correlation_id"`
	Error         struct {
		Code      string `json:"code"`
		Retryable *bool  `json:"retryable"`
	} `json:"error"`
}
