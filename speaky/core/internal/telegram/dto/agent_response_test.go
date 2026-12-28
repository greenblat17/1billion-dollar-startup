package dto

import (
	"encoding/json"
	"testing"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

func TestReplyValidatesIdentityAndBinding(t *testing.T) {
	for _, body := range []string{
		`{"student_id":"other","messages":[{"message_id":"m","text":"x"}],"workflow_instance_id":null,"final_message_id":null}`,
		`{"request_id":"other","messages":[{"message_id":"m","text":"x"}],"workflow_instance_id":null,"final_message_id":null}`,
		`{"messages":[{"message_id":"m","text":"x"}],"workflow_instance_id":"w","final_message_id":"other"}`,
		`{"messages":[{"message_id":"m","text":"x"}],"final_message_id":null}`,
		`{"messages":[{"message_id":"m","text":"x"},{"message_id":"m","text":"y"}],"workflow_instance_id":null,"final_message_id":null}`,
	} {
		r := TurnResponse{StudentID: "s", RequestID: "r", TurnID: "t", Status: "completed"}
		if err := json.Unmarshal([]byte(body), &r); err != nil {
			t.Fatal(err)
		}
		if _, err := r.Reply(entity.Request{StudentID: "s", RequestID: "r"}, false); err == nil {
			t.Fatal(body)
		}
	}
}
