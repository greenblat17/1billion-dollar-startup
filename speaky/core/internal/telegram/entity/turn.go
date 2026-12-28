package entity

import (
	"encoding/json"
	"errors"
	"time"
)

const (
	Quiet   = 2 * time.Second
	Maximum = 8 * time.Second
	Start   = "start"
	Batch   = "batch"
)

type Update struct {
	BotID, UpdateID, ChatID, SenderID, MessageID int64
	Text                                         string
}

type Message struct {
	UpdateID  string `json:"update_id"`
	MessageID string `json:"message_id"`
	Text      string `json:"text"`
}

type Input struct {
	Type      string    `json:"type"`
	UpdateID  string    `json:"update_id,omitempty"`
	MessageID string    `json:"message_id,omitempty"`
	Messages  []Message `json:"messages,omitempty"`
}

type Turn struct {
	RequestID string `json:"request_id"`
	StudentID string `json:"student_id"`
	Input     Input  `json:"input"`
}

func Freeze(requestID, studentID, kind string, messages []Message) (json.RawMessage, error) {
	input := Input{Type: kind}
	switch {
	case kind == Start && len(messages) == 1 && messages[0].Text == "/start":
		input.UpdateID = messages[0].UpdateID
		input.MessageID = messages[0].MessageID
	case kind == Batch && len(messages) > 0:
		for _, m := range messages {
			if m.Text == "" || m.Text == "/start" {
				return nil, errors.New("invalid batch source")
			}
		}
		input.Messages = messages
	default:
		return nil, errors.New("invalid turn sources")
	}
	return json.Marshal(Turn{RequestID: requestID, StudentID: studentID, Input: input})
}
