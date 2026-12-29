package service

import (
	"context"
	"errors"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type Students interface {
	LockExecution(context.Context, students.StudentID) (students.Execution, error)
	GetContext(context.Context, students.StudentID) (students.StudentContext, error)
}

type Repository interface {
	CurrentTrial(context.Context, students.StudentID) (entity.Trial, error)
	TrialOperation(context.Context, students.StudentID, students.OperationID) (entity.Trial, error)
	CheckConflicts(context.Context, students.StudentID, entity.Schedule) error
	SaveTrial(context.Context, students.StudentID, students.OperationID, entity.Schedule, []time.Time) (entity.LessonID, error)
}

type TransactionManager interface {
	WithinTransaction(context.Context, func(context.Context) error) error
}

type Service struct {
	students Students
	repo     Repository
	tx       TransactionManager
}

func New(students Students, repo Repository, tx TransactionManager) *Service {
	return &Service{students: students, repo: repo, tx: tx}
}

func (s *Service) CurrentTrial(ctx context.Context, id students.StudentID) (entity.Trial, error) {
	return s.repo.CurrentTrial(ctx, id)
}

func (s *Service) TrialOperation(ctx context.Context, id students.StudentID, op students.OperationID) (entity.Trial, error) {
	return s.repo.TrialOperation(ctx, id, op)
}

func (s *Service) ScheduleTrial(ctx context.Context, id students.StudentID, op students.OperationID, execution students.Execution, schedule entity.Schedule) (entity.Trial, error) {
	var trial entity.Trial
	err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		current, err := s.students.LockExecution(ctx, id)
		if err != nil {
			return err
		}
		trial, err = s.repo.TrialOperation(ctx, id, op)
		if err == nil {
			if trial.Schedule != schedule {
				return students.ErrConflict
			}
			return nil
		}
		if !errors.Is(err, students.ErrNotFound) {
			return err
		}
		if current != execution || !current.Deadline.After(time.Now()) {
			return students.ErrForbidden
		}
		profile, err := s.students.GetContext(ctx, id)
		if err != nil {
			return err
		}
		if profile.Goal == nil {
			return entity.ErrGoalRequired
		}
		if err := s.repo.CheckConflicts(ctx, id, schedule); err != nil {
			return err
		}
		now := time.Now()
		if !current.Deadline.After(now) {
			return students.ErrForbidden
		}
		if !schedule.StartsAt.After(now) {
			return entity.ErrInvalidSchedule
		}
		lessonID, err := s.repo.SaveTrial(ctx, id, op, schedule, schedule.Reminders(now))
		if err != nil {
			return err
		}
		trial = entity.Trial{ID: lessonID, Schedule: schedule, Status: "scheduled"}
		return nil
	})
	if err != nil {
		return entity.Trial{}, err
	}
	return trial, nil
}
