package handlers

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"strconv"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/handlers/voiceapi"
	api "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/handlers/voiceapi/internalapi"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

func decode(r *http.Request, target any, required ...string) bool {
	media, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if err != nil || media != "application/json" {
		return false
	}
	const limit = 64 << 10
	body, err := io.ReadAll(io.LimitReader(r.Body, limit+1))
	if err != nil || len(body) > limit {
		return false
	}
	var fields map[string]json.RawMessage
	if json.Unmarshal(body, &fields) != nil || fields == nil {
		return false
	}
	for _, name := range required {
		if fields[name] == nil || string(fields[name]) == "null" {
			return false
		}
	}
	if raw, ok := fields["voice_session_id"]; ok && string(raw) == "null" {
		return false
	}
	dec := json.NewDecoder(bytes.NewReader(body))
	dec.DisallowUnknownFields()
	return dec.Decode(target) == nil
}

func (h *Voice) ClientReady(w http.ResponseWriter, r *http.Request, id string, p voiceapi.ClientReadyParams) {
	login, err := telegramLogin(r.Header.Values("X-Telegram-Init-Data"), h.BotToken)
	if err != nil {
		failure(w, err)
		return
	}
	var b voiceapi.ClientReady
	if p.IdempotencyKey == "" || !decode(r, &b, "ready") || b.ConnectionEpoch < 1 || b.VoiceSessionId == "" {
		reject(w, 422, "INVALID_REQUEST")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.Timeout)
	defer cancel()
	l, err := h.Service.ClientReady(ctx, login, entity.LessonID(id), entity.VoiceOperation{Source: "client", Key: p.IdempotencyKey, Session: entity.VoiceSessionID(b.VoiceSessionId), Epoch: b.ConnectionEpoch, Value: strconv.FormatBool(b.Ready)})
	if err != nil {
		failure(w, err)
		return
	}
	write(w, 200, snapshot(l))
}

func (h *Voice) EndLesson(w http.ResponseWriter, r *http.Request, id string, p voiceapi.EndLessonParams) {
	login, err := telegramLogin(r.Header.Values("X-Telegram-Init-Data"), h.BotToken)
	if err != nil {
		failure(w, err)
		return
	}
	var b voiceapi.End
	if p.IdempotencyKey == "" || !decode(r, &b) || b.VoiceSessionId != nil && *b.VoiceSessionId == "" {
		reject(w, 422, "INVALID_REQUEST")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.Timeout)
	defer cancel()
	l, err := h.Service.End(ctx, login, entity.LessonID(id))
	if err != nil {
		failure(w, err)
		return
	}
	if l.Terminal() {
		write(w, 200, snapshot(l))
		return
	}
	write(w, 202, voiceapi.EndAccepted{Lesson: snapshot(l), StopIntentId: l.StopIntentID})
}

func internalFailure(w http.ResponseWriter, r *http.Request, err error) {
	status, code := 503, "SERVICE_UNAVAILABLE"
	var voice entity.VoiceError
	switch {
	case err == nil:
		status, code = 422, "INVALID_REQUEST"
	case errors.Is(err, students.ErrForbidden):
		status, code = 403, "FORBIDDEN"
	case errors.Is(err, students.ErrNotFound) || errors.Is(err, entity.Missing):
		status, code = 404, "NOT_FOUND"
	case errors.As(err, &voice):
		status, code = 409, string(voice)
	}
	body := api.ServiceError{RequestId: rand.Text(), CorrelationId: r.Header.Get("X-Correlation-ID")}
	if body.CorrelationId == "" {
		body.CorrelationId = rand.Text()
	}
	body.Error.Code, body.Error.Message, body.Error.Retryable = code, code, status >= 500
	write(w, status, body)
}

func (h *Voice) AgentReady(w http.ResponseWriter, r *http.Request, id string, p api.AgentReadyParams) {
	var b api.AgentReady
	if !decode(r, &b, "ready") {
		internalFailure(w, r, nil)
		return
	}
	h.signal(w, r, p.XStudentID, p.XCorrelationID, id, b.Execution, entity.VoiceOperation{Source: "agent", Key: b.OperationId, Session: entity.VoiceSessionID(b.VoiceSessionId), Epoch: b.ConnectionEpoch, Value: strconv.FormatBool(b.Ready)})
}

func (h *Voice) LessonStarted(w http.ResponseWriter, r *http.Request, id string, p api.LessonStartedParams) {
	var b api.Start
	if !decode(r, &b) || b.ConversationId == "" {
		internalFailure(w, r, nil)
		return
	}
	h.signal(w, r, p.XStudentID, p.XCorrelationID, id, b.Execution, entity.VoiceOperation{Source: "start", Key: b.OperationId, Session: entity.VoiceSessionID(b.VoiceSessionId), Epoch: b.ConnectionEpoch, Value: b.ConversationId})
}

func (h *Voice) signal(w http.ResponseWriter, r *http.Request, student, trace, id string, e api.Execution, op entity.VoiceOperation) {
	if student == "" || trace == "" || op.Key == "" || op.Session == "" || op.Epoch < 1 || e.ExecutionId == "" || e.ExecutionEpoch < 1 || e.LeaseExpiresAt.IsZero() || e.LeaseExpiresAt.Location() != time.UTC {
		internalFailure(w, r, nil)
		return
	}
	grant := students.Execution{ID: students.ExecutionID(e.ExecutionId), Epoch: e.ExecutionEpoch, Deadline: e.LeaseExpiresAt}
	ctx, cancel := context.WithTimeout(r.Context(), h.Timeout)
	defer cancel()
	l, err := h.Service.AgentSignal(ctx, students.StudentID(student), entity.LessonID(id), op, grant)
	if err != nil {
		internalFailure(w, r, err)
		return
	}
	if op.Source == "start" {
		write(w, 200, api.StartAck{OperationId: op.Key, VoiceSessionId: string(op.Session), ConnectionEpoch: op.Epoch, StartedAt: *l.StartedAt})
		return
	}
	write(w, 200, api.OperationAck{OperationId: op.Key})
}

func (h *Voice) LessonResults(w http.ResponseWriter, r *http.Request, p api.LessonResultsParams) {
	var b api.LessonResults
	if !decode(r, &b, "required_stages_completed", "farewell_delivered", "transcript_complete", "duration_seconds", "transcript_to_sequence_no") ||
		p.XCorrelationID == "" || p.XStudentID == "" || b.StudentId != p.XStudentID || b.LessonId == "" || b.ResultId == "" || b.VoiceSessionId == "" || b.ConversationId == "" ||
		!b.TerminationReason.Valid() || !b.WorkflowStatus.Valid() || !b.EndStage.Valid() || b.CompletedStages == nil || b.TranscriptToSequenceNo < 0 || b.DurationSeconds < 0 {
		internalFailure(w, r, nil)
		return
	}
	seen := make(map[api.LessonResultsCompletedStages]bool)
	for _, stage := range b.CompletedStages {
		if !stage.Valid() || seen[stage] {
			internalFailure(w, r, nil)
			return
		}
		seen[stage] = true
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.Timeout)
	defer cancel()
	payload, err := json.Marshal(b)
	if err == nil {
		err = h.Service.Finalize(ctx, students.StudentID(b.StudentId), entity.LessonID(b.LessonId), entity.VoiceResult{
			ID: b.ResultId, Session: entity.VoiceSessionID(b.VoiceSessionId), Conversation: b.ConversationId, Reason: string(b.TerminationReason), EndStage: string(b.EndStage),
			RequiredCompleted: b.RequiredStagesCompleted, FarewellDelivered: b.FarewellDelivered, Duration: b.DurationSeconds, Payload: payload})
	}
	if err != nil {
		internalFailure(w, r, err)
		return
	}
	write(w, 200, api.ResultAck{ResultId: b.ResultId})
}
