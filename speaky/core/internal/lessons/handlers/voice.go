package handlers

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"mime"
	"net/http"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/handlers/voiceapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/service"
)

type Voice struct {
	Service             *service.Voice
	BotToken, ServerURL string
	Timeout             time.Duration
}

func (h *Voice) Routes() http.Handler {
	return voiceapi.HandlerWithOptions(h, voiceapi.ChiServerOptions{ErrorHandlerFunc: func(w http.ResponseWriter, _ *http.Request, _ error) {
		reject(w, http.StatusBadRequest, "INVALID_REQUEST")
	}})
}

func (h *Voice) GetLesson(w http.ResponseWriter, r *http.Request, id string) {
	login, err := telegramLogin(r.Header.Values("X-Telegram-Init-Data"), h.BotToken)
	if err != nil {
		failure(w, err)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.Timeout)
	defer cancel()
	l, err := h.Service.Snapshot(ctx, login, entity.LessonID(id))
	if err != nil {
		failure(w, err)
		return
	}
	write(w, http.StatusOK, snapshot(l))
}

func (h *Voice) JoinLesson(w http.ResponseWriter, r *http.Request, id string, p voiceapi.JoinLessonParams) {
	login, err := telegramLogin(r.Header.Values("X-Telegram-Init-Data"), h.BotToken)
	if err != nil {
		failure(w, err)
		return
	}
	if p.IdempotencyKey == "" {
		reject(w, http.StatusBadRequest, "INVALID_REQUEST")
		return
	}
	media, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	dec := json.NewDecoder(r.Body)
	var body voiceapi.Join
	dec.DisallowUnknownFields()
	if err != nil || media != "application/json" || dec.Decode(&body) != nil || dec.Decode(new(any)) != io.EOF || !body.Intent.Valid() {
		reject(w, http.StatusUnprocessableEntity, "INVALID_REQUEST")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.Timeout)
	defer cancel()
	l, token, err := h.Service.Join(ctx, login, entity.LessonID(id), p.IdempotencyKey, string(body.Intent))
	if err != nil {
		failure(w, err)
		return
	}
	out := voiceapi.Connection{VoiceSessionId: string(l.Session), ConnectionEpoch: l.Epoch, Lesson: snapshot(l)}
	out.Connection.RoomName = l.Room
	out.Connection.ServerUrl = h.ServerURL
	out.Connection.ParticipantToken = token
	write(w, http.StatusOK, out)
}

func failure(w http.ResponseWriter, err error) {
	var code entity.VoiceError
	if errors.Is(err, context.DeadlineExceeded) {
		reject(w, http.StatusGatewayTimeout, "UPSTREAM_TIMEOUT")
		return
	}
	if !errors.As(err, &code) {
		for errors.Unwrap(err) != nil {
			err = errors.Unwrap(err)
		}
		slog.Error("voice request failed", "cause", fmt.Sprintf("%T", err))
		reject(w, http.StatusServiceUnavailable, "SERVICE_UNAVAILABLE")
		return
	}
	status := http.StatusConflict
	switch code {
	case entity.AuthInvalid, entity.AuthExpired:
		status = http.StatusUnauthorized
	case entity.AccessDenied:
		status = http.StatusForbidden
	case entity.Missing:
		status = http.StatusNotFound
	}
	reject(w, status, voiceapi.PublicErrorCode(code))
}

func reject(w http.ResponseWriter, status int, code voiceapi.PublicErrorCode) {
	write(w, status, voiceapi.PublicError{RequestId: rand.Text(), Code: code})
}

func write(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(value)
}

func section[T any](field **T) *T {
	*field = new(T)
	return *field
}

func snapshot(l entity.VoiceLesson) voiceapi.Snapshot {
	out := voiceapi.Snapshot{LessonId: string(l.ID), Type: voiceapi.SnapshotType(l.Type), Status: voiceapi.SnapshotStatus(l.Status),
		Revision: l.Revision, ScheduledAt: l.ScheduledAt, DurationMinutes: int(l.DurationMinutes), StartedAt: l.StartedAt, ServerTime: l.ServerTime}
	intent, reason := l.Availability()
	out.Availability.CanJoin = intent == "join"
	out.Availability.CanResume = intent == "resume"
	out.Availability.OpensAt = l.OpensAt()
	out.Availability.ClosesAt = l.ClosesAt()
	if reason != "" {
		out.Availability.Reason = new(string(reason))
	}
	if l.EndedAt != nil {
		c := section(&out.Completion)
		c.EndedAt = *l.EndedAt
		c.DurationSeconds = l.DurationSeconds
	}
	if l.Session != "" && !l.Terminal() {
		s := section(&out.VoiceSession)
		s.VoiceSessionId = string(l.Session)
		s.ConnectionEpoch = l.Epoch
		s.ClientReady = l.ClientReady
		s.AgentReady = l.AgentReady
		s.RecoveryDeadline = l.RecoveryDeadline
	}
	if l.StopIntentID != "" {
		s := section(&out.StopIntent)
		s.Id = l.StopIntentID
		s.AcceptedAt = l.StopAcceptedAt
	}
	if l.Timer != nil {
		t := section(&out.Timer)
		t.AsOf = l.Timer.AsOf
		t.ElapsedMs = l.Timer.ElapsedMS
		t.Running = l.Timer.Running
	}
	return out
}
