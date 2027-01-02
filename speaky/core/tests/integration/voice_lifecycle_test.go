package integration_test

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/handlers/voiceapi"
)

func postVoice(ctx context.Context, h http.Handler, path, body string, f *voiceFixture) *httptest.ResponseRecorder {
	r := httptest.NewRequestWithContext(ctx, "POST", path, strings.NewReader(body))
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("Authorization", "Bearer private")
	r.Header.Set("X-Student-ID", f.student)
	r.Header.Set("X-Correlation-ID", "race")
	r.Header.Set("X-Telegram-Init-Data", f.login)
	r.Header.Set("Idempotency-Key", "end")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	return w
}

func TestVoiceStartEnd(t *testing.T) {
	for _, order := range []string{"end-first", "start-first", "race", "expired", "lost"} {
		t.Run(order, func(t *testing.T) {
			f := newVoice(t, "http://127.0.0.1:7880", "wss://local", "test")
			private, err := app.NewDependencies(f.db).NewAgentRoutes("private", 5*time.Second)
			if err != nil {
				t.Fatal(err)
			}
			deadline := time.Now().UTC().Truncate(time.Microsecond).Add(30 * time.Second)
			if _, err = f.db.ExecContext(t.Context(), "UPDATE core.students SET execution_id=$1,execution_epoch=1,lease_expires_at=$2 WHERE id=$3", f.session, deadline, f.student); err != nil {
				t.Fatal(err)
			}
			f.update(t, fmt.Sprintf("voice_session_id='%[1]s',connection_epoch=1,dispatch_id='d',conversation_id='c',workflow_instance_id='w',room_name='speaky_%[1]s',participant_identity='p',client_ready=true,agent_ready=true,startup_deadline=now()+interval '30 seconds'", f.session))
			if order == "expired" {
				f.update(t, "startup_deadline=now()")
			}
			if order == "lost" {
				f.update(t, "connection_epoch=2,agent_ready=false,client_ready=false")
			}
			body := fmt.Sprintf(`{"operation_id":"start","voice_session_id":"%s","conversation_id":"c","connection_epoch":1,"execution":{"execution_id":"%s","execution_epoch":1,"lease_expires_at":"%s"}}`, f.session, f.session, deadline.Format(time.RFC3339Nano))
			start := func() *httptest.ResponseRecorder {
				return postVoice(t.Context(), private, "/internal/core/v1/lessons/"+f.lesson+"/started", body, f)
			}
			stop := func() *httptest.ResponseRecorder {
				return postVoice(t.Context(), f.core.Config.Handler, "/v1/lessons/"+f.lesson+"/end", `{"voice_session_id":"obsolete"}`, f)
			}
			var ack, ending *httptest.ResponseRecorder
			switch order {
			case "end-first":
				ending = stop()
				ack = start()
			case "race":
				ch := make(chan *httptest.ResponseRecorder, 1)
				go func() { ch <- start() }()
				ending = stop()
				ack = <-ch
			default:
				ack = start()
				ending = stop()
			}
			var accepted, repeat voiceapi.EndAccepted
			if ending.Code != 202 || json.Unmarshal(ending.Body.Bytes(), &accepted) != nil || json.Unmarshal(stop().Body.Bytes(), &repeat) != nil || accepted.StopIntentId == "" || accepted.StopIntentId != repeat.StopIntentId {
				t.Fatalf("End %d %s", ending.Code, ending.Body)
			}
			started := accepted.Lesson.StartedAt != nil
			if (ack.Code != 409 && ack.Code != 200) || started != (ack.Code == 200) || order != "race" && started != (order == "start-first") {
				t.Fatalf("started=%t status=%d %s", started, ack.Code, ack.Body)
			}
			if _, err = f.db.ExecContext(t.Context(), "UPDATE core.students SET lease_expires_at=now() WHERE id=$1", f.student); err != nil {
				t.Fatal(err)
			}
			if started {
				if replay := start(); replay.Code != 200 || replay.Body.String() != ack.Body.String() {
					t.Fatal("committed start could not be reconciled after release")
				}
			} else if start().Code == 200 {
				t.Fatal("late start")
			}
			result := fmt.Sprintf(`{"result_id":"%s","lesson_id":"%s","voice_session_id":"%s","student_id":"%s","conversation_id":"c","workflow_status":"aborted","termination_reason":"user_end","end_stage":"introduction","completed_stages":[],"required_stages_completed":false,"farewell_delivered":false,"transcript_complete":false,"transcript_to_sequence_no":0,"duration_seconds":0}`, f.lesson, f.lesson, f.session, f.student)
			send := func(b string) int {
				return postVoice(t.Context(), private, "/internal/core/v1/lesson-results", b, f).Code
			}
			if first, replay := send(result), send(result); first != 200 || replay != 200 || send(strings.Replace(result, "introduction", "conversation", 1)) != 409 {
				t.Fatal("result replay or conflict")
			}
			final := stop()
			var snapshot voiceapi.Snapshot
			want := voiceapi.Cancelled
			if started {
				want = voiceapi.EndedEarly
			}
			if final.Code != 200 || json.Unmarshal(final.Body.Bytes(), &snapshot) != nil || snapshot.Status != want || snapshot.Completion == nil {
				t.Fatalf("terminal End %d %s", final.Code, final.Body)
			}
			t.Log("start", ack.Code, "result", snapshot.Status)
		})
	}
}
