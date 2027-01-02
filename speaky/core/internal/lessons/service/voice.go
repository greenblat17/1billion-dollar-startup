package service

import (
	"context"
	"errors"
	"time"

	voiceDTO "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/dto"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type VoiceRepository interface {
	LockLesson(context.Context, students.StudentID, entity.LessonID) error
	RecordSignal(context.Context, entity.LessonID, entity.VoiceOperation) (bool, error)
	SaveVoice(context.Context, entity.VoiceLesson) error
	PendingCommands(context.Context) ([]voiceDTO.VoiceCommand, error)
	ConfirmCommand(context.Context, voiceDTO.VoiceCommand) error
	WithAdmission(context.Context, students.StudentID, func(context.Context) error) error
	VoiceLesson(context.Context, students.StudentID, entity.LessonID, []byte) (entity.VoiceLesson, error)
	JoinAttempt(context.Context, entity.LessonID, string) (entity.Attempt, error)
	RecordJoin(context.Context, entity.LessonID, string, string, int64) (entity.Attempt, error)
	BindVoice(context.Context, students.StudentID, entity.VoiceLesson, entity.Reservation, string) error
	ConfirmDispatch(context.Context, students.StudentID, entity.VoiceLesson, string, []byte) error
}

type VoiceAgent interface {
	Command(context.Context, voiceDTO.VoiceCommand) error
	Prepare(context.Context, students.StudentID, entity.VoiceLesson, entity.Attempt) (entity.Reservation, error)
	Session(context.Context, students.StudentID, entity.VoiceLesson) (*entity.Timer, error)
}

type Rooms interface {
	Close(context.Context, string) error
	Dispatch(context.Context, entity.Reservation, string) (string, error)
	Token(entity.Reservation) (string, error)
}

type Voice struct {
	Tx       TransactionManager
	Students interface {
		LockExecution(context.Context, students.StudentID) (students.Execution, error)
		ResolveStudent(context.Context, dto.TelegramUpdate) (students.StudentID, error)
	}
	Repo  VoiceRepository
	Agent VoiceAgent
	Rooms Rooms
}

func (v *Voice) student(ctx context.Context, login entity.Login) (students.StudentID, error) {
	student, err := v.Students.ResolveStudent(ctx, dto.TelegramUpdate{VerifiedUserID: login.TelegramID, SenderID: login.TelegramID})
	if errors.Is(err, students.ErrNotFound) {
		return "", entity.AccessDenied
	}
	return student, err
}

func (v *Voice) read(ctx context.Context, student students.StudentID, login entity.Login, id entity.LessonID) (entity.VoiceLesson, error) {
	l, err := v.Repo.VoiceLesson(ctx, student, id, login.Fingerprint)
	if err != nil {
		return entity.VoiceLesson{}, err
	}
	l.ServerTime = time.Now().UTC()
	return l, l.CheckLogin(login)
}

func (v *Voice) Snapshot(ctx context.Context, login entity.Login, id entity.LessonID) (entity.VoiceLesson, error) {
	student, err := v.student(ctx, login)
	if err != nil {
		return entity.VoiceLesson{}, err
	}
	l, err := v.read(ctx, student, login, id)
	if err == nil && l.Status == "in_progress" && l.Session != "" && l.StopIntentID == "" {
		l.Timer, _ = v.Agent.Session(ctx, student, l)
	}
	return l, err
}

func (v *Voice) Join(ctx context.Context, login entity.Login, id entity.LessonID, key, intent string) (entity.VoiceLesson, string, error) {
	student, err := v.student(ctx, login)
	if err != nil {
		return entity.VoiceLesson{}, "", err
	}
	var lesson entity.VoiceLesson
	var token string
	err = v.Repo.WithAdmission(ctx, student, func(ctx context.Context) error {
		var err error
		lesson, token, err = v.connect(ctx, student, login, id, key, intent)
		return err
	})
	return lesson, token, err
}

func (v *Voice) connect(ctx context.Context, student students.StudentID, login entity.Login, id entity.LessonID, key, intent string) (entity.VoiceLesson, string, error) {
	l, err := v.read(ctx, student, login, id)
	if err != nil {
		return l, "", err
	}
	op, err := v.Repo.JoinAttempt(ctx, id, key)
	if err != nil {
		return l, "", err
	}
	if err := l.Admit(intent, op); err != nil {
		return l, "", err
	}
	if op.RequestID == "" {
		op, err = v.Repo.RecordJoin(ctx, id, key, intent, l.Epoch+1)
		if err != nil {
			return l, "", err
		}
	}
	replay := op.Epoch == l.Epoch
	var timer *entity.Timer
	if !replay {
		l, err = v.prepare(ctx, student, login, l, op)
		if err != nil {
			return l, "", err
		}
	}
	if replay || l.StartedAt != nil {
		timer, err = v.Agent.Session(ctx, student, l)
		if err != nil {
			return l, "", err
		}
	}
	dispatch, err := v.Rooms.Dispatch(ctx, l.Reservation, l.DispatchID)
	if err != nil {
		return l, "", err
	}
	if err := v.Repo.ConfirmDispatch(ctx, student, l, dispatch, login.Fingerprint); err != nil {
		return l, "", err
	}
	l, err = v.read(ctx, student, login, id)
	if err != nil {
		return l, "", err
	}
	if err := l.Admit(intent, op); err != nil {
		return l, "", err
	}
	if l.Epoch != op.Epoch || l.DispatchID != dispatch {
		return l, "", entity.Stale
	}
	l.Timer = timer
	token, err := v.Rooms.Token(l.Reservation)
	return l, token, err
}

func (v *Voice) prepare(ctx context.Context, student students.StudentID, login entity.Login, l entity.VoiceLesson, op entity.Attempt) (entity.VoiceLesson, error) {
	r, err := v.Agent.Prepare(ctx, student, l, op)
	if err != nil {
		return l, err
	}
	if l.Session != "" {
		expected := l.Reservation
		expected.Epoch = op.Epoch
		if r != expected {
			return l, entity.Stale
		}
	}
	current, err := v.read(ctx, student, login, l.ID)
	if err != nil {
		return l, err
	}
	if err := current.Admit(op.Intent, op); err != nil {
		return l, err
	}
	if err := v.Repo.BindVoice(ctx, student, l, r, op.RequestID); err != nil {
		return l, err
	}
	l.Reservation = r
	return l, nil
}
