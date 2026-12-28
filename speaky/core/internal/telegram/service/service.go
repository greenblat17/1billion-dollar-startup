package service

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	studentdto "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/dto"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
)

type TransactionManager interface {
	WithinTransaction(context.Context, func(context.Context) error) error
}

type StudentService interface {
	ResolveStudent(context.Context, studentdto.TelegramUpdate) (students.StudentID, error)
	LockForTurn(context.Context, students.StudentID) (bool, error)
}

type IntakeRepository interface {
	Pending(context.Context) ([]entity.TurnID, error)
	LockChat(context.Context, entity.ChatID) error
	RecordReceipt(context.Context, entity.Update, time.Time) (int64, bool, error)
	Latest(context.Context, students.StudentID) (*entity.Turn, error)
	SaveUpdate(context.Context, students.StudentID, entity.Update, int64, entity.TurnPlan) error
	LockPending(context.Context, entity.TurnID) (*entity.Turn, students.StudentID, error)
	Blocked(context.Context, students.StudentID, entity.TurnID) (bool, error)
	Sources(context.Context, entity.TurnID) ([]entity.Message, error)
	Finish(context.Context, entity.Turn, json.RawMessage, error) error
	NeedsReplacement(context.Context, entity.JobID, bool) (bool, error)
	Enqueue(context.Context, entity.TurnID) error
	Frozen(context.Context, students.StudentID) ([]json.RawMessage, error)
}

type Service struct {
	repo     IntakeRepository
	students StudentService
	tx       TransactionManager
	now      func() time.Time
}

func New(repo IntakeRepository, students StudentService, tx TransactionManager, now func() time.Time) *Service {
	return &Service{repo: repo, students: students, tx: tx, now: now}
}

func (s *Service) Accept(ctx context.Context, u entity.Update) error {
	return s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		return s.accept(ctx, u)
	})
}

func (s *Service) accept(ctx context.Context, u entity.Update) error {
	if err := s.repo.LockChat(ctx, u.ChatID); err != nil {
		return err
	}
	now := s.now().UTC().Truncate(time.Microsecond)
	seq, recorded, err := s.repo.RecordReceipt(ctx, u, now)
	if err != nil {
		return err
	}
	if !recorded || u.Text == "" {
		return nil
	}
	start := u.Text == "/start"
	student, err := s.students.ResolveStudent(ctx, studentdto.TelegramUpdate{
		VerifiedUserID: int64(u.ChatID),
		SenderID:       int64(u.SenderID),
		IsStart:        start,
	})
	if errors.Is(err, students.ErrNotFound) {
		return nil
	}
	if err != nil {
		return err
	}

	// Match the worker's lock order. Eligibility may change while waiting for a turn.
	plan := entity.TurnPlan{Kind: entity.Start, OpenedAt: now, DueAt: now}
	if !start {
		previous, err := s.repo.Latest(ctx, student)
		if err != nil {
			return err
		}
		plan = entity.PlanBatch(previous, now)
	}
	active, err := s.students.LockForTurn(ctx, student)
	if err != nil {
		return err
	}
	if !active {
		return nil
	}
	return s.repo.SaveUpdate(ctx, student, u, seq, plan)
}

var (
	ErrOwnershipTransferred = errors.New("ownership transferred")
	ErrDeleting             = errors.New("student pending deletion")
)

// Freeze returns a positive delay when the current job must be rescheduled.
func (s *Service) Freeze(ctx context.Context, id entity.TurnID, job entity.JobID) (time.Duration, error) {
	var wait time.Duration
	// A terminal failure must be stored before the worker reports it to River.
	var failure error
	err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		turn, student, err := s.repo.LockPending(ctx, id)
		if err != nil || turn == nil {
			return err
		}
		if turn.JobID != job {
			return ErrOwnershipTransferred
		}
		active, err := s.students.LockForTurn(ctx, student)
		if err != nil {
			return err
		}
		if !active {
			failure = ErrDeleting
			return s.repo.Finish(ctx, *turn, nil, failure)
		}
		if delay := turn.DueAt.Sub(s.now()); delay > 0 {
			wait = delay
			return nil
		}
		blocked, err := s.repo.Blocked(ctx, student, id)
		if err != nil {
			return err
		}
		if blocked {
			wait = time.Second
			return nil
		}
		messages, err := s.repo.Sources(ctx, id)
		if err != nil {
			return err
		}
		var payload json.RawMessage
		payload, failure = dto.MarshalTurn(*turn, student, messages)
		return s.repo.Finish(ctx, *turn, payload, failure)
	})
	if err != nil {
		return 0, err
	}
	return wait, failure
}

func (s *Service) RecoverPending(ctx context.Context, startup bool) error {
	ids, err := s.repo.Pending(ctx)
	if err != nil {
		return err
	}
	for _, id := range ids {
		if err := s.recoverTurn(ctx, id, startup); err != nil {
			return err
		}
	}
	return nil
}

func (s *Service) recoverTurn(ctx context.Context, id entity.TurnID, startup bool) error {
	return s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		turn, student, err := s.repo.LockPending(ctx, id)
		if err != nil || turn == nil {
			return err
		}
		replace, err := s.repo.NeedsReplacement(ctx, turn.JobID, startup)
		if err != nil || !replace {
			return err
		}
		active, err := s.students.LockForTurn(ctx, student)
		if err != nil {
			return err
		}
		if !active {
			return s.repo.Finish(ctx, *turn, nil, ErrDeleting)
		}
		return s.repo.Enqueue(ctx, id)
	})
}

func (s *Service) Frozen(ctx context.Context, id students.StudentID) ([]json.RawMessage, error) {
	var turns []json.RawMessage
	err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		active, err := s.students.LockForTurn(ctx, id)
		if errors.Is(err, students.ErrNotFound) {
			return nil
		}
		if err != nil || !active {
			return err
		}
		turns, err = s.repo.Frozen(ctx, id)
		return err
	})
	if err != nil {
		return nil, err
	}
	return turns, nil
}
