package repository

import (
	"context"
	"database/sql"
	"database/sql/driver"
	"errors"
	"time"

	"github.com/sqlc-dev/pqtype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/repository/generated"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type admissionKey int

const admissionConnection admissionKey = iota

func (p *Postgres) WithAdmission(ctx context.Context, student students.StudentID, fn func(context.Context) error) error {
	conn, err := p.pool.Conn(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = conn.Close() }()
	q := generated.New(conn)
	defer func() {
		released, err := q.UnlockVoiceAdmission(ctx, string(student))
		if err != nil || !released {
			_ = conn.Raw(func(any) error { return driver.ErrBadConn })
		}
	}()
	if err := q.LockVoiceAdmission(ctx, string(student)); err != nil {
		return err
	}
	return fn(context.WithValue(ctx, admissionConnection, q))
}

func (p *Postgres) voice(ctx context.Context) *generated.Queries {
	if tx := db.Transaction(ctx, p.pool); tx != nil {
		return generated.New(tx)
	}
	if q, ok := ctx.Value(admissionConnection).(*generated.Queries); ok {
		return q
	}
	return generated.New(p.pool)
}

func utc(t sql.NullTime) *time.Time {
	if !t.Valid {
		return nil
	}
	at := t.Time.UTC()
	return &at
}

func (p *Postgres) VoiceLesson(ctx context.Context, student students.StudentID, lesson entity.LessonID, fingerprint []byte) (entity.VoiceLesson, error) {
	r, err := p.voice(ctx).ReadVoiceLesson(ctx, generated.ReadVoiceLessonParams{ID: string(lesson), StudentID: string(student), Fingerprint: fingerprint})
	if errors.Is(err, sql.ErrNoRows) {
		return entity.VoiceLesson{}, entity.Missing
	}
	if err != nil {
		return entity.VoiceLesson{}, err
	}
	return entity.VoiceLesson{
		ID: lesson, Type: r.LessonType, Status: r.Status, Revision: r.Revision,
		ScheduledAt: r.StartsAt.UTC(), DurationMinutes: r.DurationMinutes, StartedAt: utc(r.StartedAt),
		Reservation: entity.Reservation{
			Session: entity.VoiceSessionID(r.VoiceSessionID.String), Epoch: r.ConnectionEpoch,
			Conversation: r.ConversationID.String, Workflow: r.WorkflowInstanceID.String,
			Room: r.RoomName.String, Participant: r.ParticipantIdentity.String,
		},
		DispatchID: r.DispatchID.String, JoinRequestID: r.JoinRequestID.String,
		ClientReady: r.ClientReady, AgentReady: r.AgentReady, RecoveryDeadline: utc(r.RecoveryDeadline),
		StopIntentID: r.StopIntentID.String, StopAcceptedAt: r.StopAcceptedAt.Time.UTC(),
		StartupDeadline: utc(r.StartupDeadline), EndedAt: utc(r.EndedAt), DurationSeconds: int(r.DurationSeconds.Int64),
		Command: r.VoiceCommand.String, CommandID: r.CommandID.String, ResultID: r.ResultID.String, Result: r.VoiceResult.RawMessage,
		Busy: r.Busy, Bound: r.Bound, Joined: r.Joined,
	}, nil
}

func (p *Postgres) JoinAttempt(ctx context.Context, lesson entity.LessonID, key string) (entity.Attempt, error) {
	j, err := p.voice(ctx).ReadJoin(ctx, generated.ReadJoinParams{LessonID: string(lesson), IdempotencyKey: key})
	if errors.Is(err, sql.ErrNoRows) {
		return entity.Attempt{}, nil
	}
	return entity.Attempt{RequestID: j.RequestID, Intent: j.Intent, Epoch: j.ConnectionEpoch}, err
}

func (p *Postgres) RecordJoin(ctx context.Context, lesson entity.LessonID, key, intent string, epoch int64) (entity.Attempt, error) {
	id, err := p.voice(ctx).RecordJoin(ctx, generated.RecordJoinParams{
		LessonID: string(lesson), IdempotencyKey: key, Intent: intent, ConnectionEpoch: epoch,
	})
	return entity.Attempt{RequestID: id, Intent: intent, Epoch: epoch}, err
}

func present(s string) sql.NullString { return sql.NullString{String: s, Valid: true} }

func (p *Postgres) BindVoice(ctx context.Context, student students.StudentID, l entity.VoiceLesson, r entity.Reservation, requestID string) error {
	n, err := p.voice(ctx).BindVoice(ctx, generated.BindVoiceParams{
		ID: string(l.ID), StudentID: string(student), Revision: l.Revision, JoinRequestID: present(requestID),
		VoiceSessionID: present(string(r.Session)), ConnectionEpoch: r.Epoch,
		ConversationID: present(r.Conversation), WorkflowInstanceID: present(r.Workflow),
		RoomName: present(r.Room), ParticipantIdentity: present(r.Participant),
	})
	if err == nil && n == 0 {
		return entity.Stale
	}
	return err
}

func (p *Postgres) ConfirmDispatch(ctx context.Context, student students.StudentID, l entity.VoiceLesson, id string, fingerprint []byte) error {
	q := p.voice(ctx)
	n, err := q.ConfirmDispatch(ctx, generated.ConfirmDispatchParams{
		ID: string(l.ID), StudentID: string(student), ConnectionEpoch: l.Epoch, DispatchID: present(id),
	})
	if err != nil {
		return err
	}
	if n == 0 {
		return entity.Stale
	}
	return q.BindLogin(ctx, generated.BindLoginParams{LessonID: string(l.ID), StudentID: string(student), Fingerprint: fingerprint})
}

func (p *Postgres) LockLesson(ctx context.Context, student students.StudentID, lesson entity.LessonID) error {
	_, err := p.voice(ctx).LockLesson(ctx, generated.LockLessonParams{ID: string(lesson), StudentID: string(student)})
	if errors.Is(err, sql.ErrNoRows) {
		return entity.Missing
	}
	return err
}

func (p *Postgres) RecordSignal(ctx context.Context, lesson entity.LessonID, op entity.VoiceOperation) (bool, error) {
	q := p.voice(ctx)
	previous, err := q.VoiceOperation(ctx, generated.VoiceOperationParams{LessonID: string(lesson), Source: op.Source, OperationID: op.Key})
	if err == nil {
		if previous.VoiceSessionID != string(op.Session) || previous.ConnectionEpoch != op.Epoch || previous.Value != op.Value {
			return false, entity.KeyConflict
		}
		return true, nil
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return false, err
	}
	return false, q.RecordVoiceOperation(ctx, generated.RecordVoiceOperationParams{
		LessonID: string(lesson), Source: op.Source, OperationID: op.Key, VoiceSessionID: string(op.Session), ConnectionEpoch: op.Epoch, Value: op.Value,
	})
}

func optional(value string) sql.NullString { return sql.NullString{String: value, Valid: value != ""} }
func timestamp(value *time.Time) sql.NullTime {
	if value == nil {
		return sql.NullTime{}
	}
	return sql.NullTime{Time: *value, Valid: !value.IsZero()}
}

func (p *Postgres) SaveVoice(ctx context.Context, l entity.VoiceLesson) error {
	return p.voice(ctx).SaveVoiceState(ctx, generated.SaveVoiceStateParams{
		ID: string(l.ID), Status: l.Status, StartedAt: timestamp(l.StartedAt), ConnectionEpoch: l.Epoch,
		ClientReady: l.ClientReady, AgentReady: l.AgentReady, RecoveryDeadline: timestamp(l.RecoveryDeadline),
		StopIntentID: optional(l.StopIntentID), StopAcceptedAt: timestamp(&l.StopAcceptedAt),
		VoiceCommand: optional(l.Command), CommandID: optional(l.CommandID),
		EndedAt: timestamp(l.EndedAt), DurationSeconds: sql.NullInt64{Int64: int64(l.DurationSeconds), Valid: l.EndedAt != nil},
		ResultID: optional(l.ResultID), VoiceResult: pqtype.NullRawMessage{RawMessage: l.Result, Valid: l.Result != nil},
	})
}

func (p *Postgres) PendingCommands(ctx context.Context) ([]dto.VoiceCommand, error) {
	rows, err := p.voice(ctx).PendingCommands(ctx)
	if err != nil {
		return nil, err
	}
	commands := make([]dto.VoiceCommand, 0, len(rows))
	for _, r := range rows {
		commands = append(commands, dto.VoiceCommand{ID: r.CommandID.String, Action: r.VoiceCommand.String, Student: students.StudentID(r.StudentID),
			Lesson: entity.LessonID(r.ID), Deadline: utc(r.RecoveryDeadline), Reservation: entity.Reservation{Session: entity.VoiceSessionID(r.VoiceSessionID.String), Epoch: r.ConnectionEpoch, Room: r.RoomName.String}})
	}
	return commands, nil
}

func (p *Postgres) ConfirmCommand(ctx context.Context, c dto.VoiceCommand) error {
	return p.voice(ctx).ConfirmCommand(ctx, generated.ConfirmCommandParams{ID: string(c.Lesson), CommandID: present(c.ID)})
}
