package dto

import (
	"encoding/json"
	"strconv"

	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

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

func MarshalTurn(turn entity.Turn, student students.StudentID, sources []entity.Message) (json.RawMessage, error) {
	if err := turn.Kind.ValidateSources(sources); err != nil {
		return nil, err
	}
	input := Input{Type: string(turn.Kind)}
	for _, m := range sources {
		updateID := strconv.FormatInt(int64(m.UpdateID), 10)
		messageID := strconv.FormatInt(int64(m.MessageID), 10)
		if turn.Kind == entity.Start {
			input.UpdateID = updateID
			input.MessageID = messageID
		} else {
			input.Messages = append(input.Messages, Message{UpdateID: updateID, MessageID: messageID, Text: m.Text})
		}
	}
	return json.Marshal(Turn{RequestID: turn.RequestID, StudentID: string(student), Input: input})
}
