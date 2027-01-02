package service

import (
	"bytes"
	"context"
	"encoding/json"
	"log/slog"
	"reflect"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

func (v *Voice) change(ctx context.Context, student students.StudentID, id entity.LessonID, login *entity.Login, apply func(context.Context, *entity.VoiceLesson, students.Execution) error) (entity.VoiceLesson, error) {
	var l entity.VoiceLesson
	err := v.Tx.WithinTransaction(ctx, func(ctx context.Context) error {
		current, err := v.Students.LockExecution(ctx, student)
		if err != nil {
			return err
		}
		if err := v.Repo.LockLesson(ctx, student, id); err != nil {
			return err
		}
		var fingerprint []byte
		if login != nil {
			fingerprint = login.Fingerprint
		}
		l, err = v.Repo.VoiceLesson(ctx, student, id, fingerprint)
		if err != nil {
			return err
		}
		l.ServerTime = time.Now().UTC().Truncate(time.Microsecond)
		if login != nil {
			if err := l.CheckLogin(*login); err != nil {
				return err
			}
		}
		return apply(ctx, &l, current)
	})
	return l, err
}

func (v *Voice) End(ctx context.Context, login entity.Login, id entity.LessonID) (entity.VoiceLesson, error) {
	student, err := v.student(ctx, login)
	if err != nil {
		return entity.VoiceLesson{}, err
	}
	return v.change(ctx, student, id, &login, func(ctx context.Context, l *entity.VoiceLesson, _ students.Execution) error {
		if l.Terminal() || l.StopIntentID != "" {
			return nil
		}
		l.Stop()
		l.Revision++
		return v.Repo.SaveVoice(ctx, *l)
	})
}

func (v *Voice) ClientReady(ctx context.Context, login entity.Login, id entity.LessonID, op entity.VoiceOperation) (entity.VoiceLesson, error) {
	student, err := v.student(ctx, login)
	if err != nil {
		return entity.VoiceLesson{}, err
	}
	return v.signal(ctx, student, id, &login, op, students.Execution{})
}

func (v *Voice) AgentSignal(ctx context.Context, student students.StudentID, id entity.LessonID, op entity.VoiceOperation, grant students.Execution) (entity.VoiceLesson, error) {
	return v.signal(ctx, student, id, nil, op, grant)
}

func (v *Voice) signal(ctx context.Context, student students.StudentID, id entity.LessonID, login *entity.Login, op entity.VoiceOperation, grant students.Execution) (entity.VoiceLesson, error) {
	return v.change(ctx, student, id, login, func(ctx context.Context, l *entity.VoiceLesson, current students.Execution) error {
		replay, err := v.Repo.RecordSignal(ctx, id, op)
		if err != nil || replay {
			return err
		}
		if login == nil && (grant.ID != students.ExecutionID(op.Session) || !current.Authorizes(grant, l.ServerTime)) {
			return students.ErrForbidden
		}
		if err := l.Apply(op); err != nil {
			return err
		}
		l.Revision++
		return v.Repo.SaveVoice(ctx, *l)
	})
}

func decodeResult(payload []byte, target *map[string]any) error {
	decoder := json.NewDecoder(bytes.NewReader(payload))
	decoder.UseNumber()
	return decoder.Decode(target)
}

func (v *Voice) Finalize(ctx context.Context, student students.StudentID, id entity.LessonID, r entity.VoiceResult) error {
	_, err := v.change(ctx, student, id, nil, func(ctx context.Context, l *entity.VoiceLesson, _ students.Execution) error {
		if l.Session != r.Session || l.Conversation != r.Conversation {
			return entity.Stale
		}
		if l.Terminal() {
			var stored, incoming map[string]any
			if l.ResultID == r.ID && decodeResult(l.Result, &stored) == nil && decodeResult(r.Payload, &incoming) == nil && reflect.DeepEqual(stored, incoming) {
				return nil
			}
			return entity.KeyConflict
		}
		if r.Reason == "user_end" && l.StopIntentID == "" {
			return entity.Stale
		}
		l.Status = l.Outcome(r)
		l.EndedAt = new(l.ServerTime)
		l.DurationSeconds = r.Duration
		l.ResultID, l.Result = r.ID, r.Payload
		l.AgentReady, l.ClientReady = false, false
		l.RecoveryDeadline = nil
		l.Command, l.CommandID = "close_room", r.ID
		return v.Repo.SaveVoice(ctx, *l)
	})
	return err
}

func (v *Voice) Deliver(ctx context.Context, timeout time.Duration) {
	ticker := time.NewTicker(150 * time.Millisecond)
	defer ticker.Stop()
	for ctx.Err() == nil {
		commands, err := v.Repo.PendingCommands(ctx)
		if err != nil && ctx.Err() == nil {
			slog.Warn("Cannot read pending voice commands")
		}
		for _, cmd := range commands {
			call, cancel := context.WithTimeout(ctx, timeout)
			if cmd.Action == "close_room" {
				err = v.Rooms.Close(call, cmd.Room)
			} else {
				err = v.Agent.Command(call, cmd)
			}
			if err == nil {
				err = v.Repo.ConfirmCommand(call, cmd)
			}
			cancel()
			if err != nil && ctx.Err() == nil {
				slog.Warn("Voice command pending", "action", cmd.Action)
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}
