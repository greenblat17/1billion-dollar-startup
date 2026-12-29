package service

import (
	"context"
	"errors"
	"reflect"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type TransactionManager interface {
	WithinTransaction(context.Context, func(context.Context) error) error
}

type Repository interface {
	ProfileOperation(context.Context, entity.StudentID, entity.OperationID) (entity.ProfileOperation, error)
	SaveProfile(context.Context, entity.ProfileWrite) (entity.Profile, error)
	LockExecution(context.Context, entity.StudentID) (entity.Execution, error)
	ExecutionOperation(context.Context, entity.OperationID) (entity.ExecutionCommand, error)
	SaveExecution(context.Context, entity.ExecutionCommand, entity.Execution) error
	GoalOperation(context.Context, entity.StudentID, entity.OperationID) (entity.Goal, error)
	SaveGoal(context.Context, entity.GoalWrite) (entity.Goal, error)
	LockStudentForTurn(context.Context, entity.StudentID) (bool, error)
	FindStudent(context.Context, int64) (entity.StudentID, error)
	RegisterStudent(context.Context, int64) (entity.StudentID, error)
	ReadContext(context.Context, entity.StudentID) (entity.StudentContext, error)
}

type Service struct {
	repo Repository
	tx   TransactionManager
}

func New(repo Repository, tx TransactionManager) *Service { return &Service{repo: repo, tx: tx} }

func (s *Service) LockForTurn(ctx context.Context, id entity.StudentID) (bool, error) {
	return s.repo.LockStudentForTurn(ctx, id)
}

func (s *Service) ResolveStudent(ctx context.Context, update dto.TelegramUpdate) (entity.StudentID, error) {
	userID := update.VerifiedUserID
	if userID <= 0 || userID != update.SenderID {
		return "", entity.ErrUntrustedIdentity
	}
	if update.IsStart {
		var id entity.StudentID
		err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
			var err error
			id, err = s.repo.RegisterStudent(ctx, userID)
			return err
		})
		if err != nil {
			return "", err
		}
		return id, nil
	}
	return s.repo.FindStudent(ctx, userID)
}

func (s *Service) GetContext(ctx context.Context, id entity.StudentID) (entity.StudentContext, error) {
	profile, err := s.repo.ReadContext(ctx, id)
	if err != nil {
		return entity.StudentContext{}, err
	}
	if profile.StudentID != id {
		return entity.StudentContext{}, entity.ErrIdentityMismatch
	}
	return profile, nil
}

func (s *Service) UpdateExecution(ctx context.Context, cmd entity.ExecutionCommand) error {
	return s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		current, err := s.repo.LockExecution(ctx, cmd.StudentID)
		if err != nil {
			return err
		}
		previous, err := s.repo.ExecutionOperation(ctx, cmd.OperationID)
		if err == nil {
			if previous.StudentID != cmd.StudentID {
				return entity.ErrIdentityMismatch
			}
			if previous != cmd {
				return entity.ErrConflict
			}
			return nil
		}
		if !errors.Is(err, entity.ErrNotFound) {
			return err
		}
		next, err := current.Next(cmd, time.Now())
		if err != nil {
			return err
		}
		return s.repo.SaveExecution(ctx, cmd, next)
	})
}

func (s *Service) GetOperationResult(ctx context.Context, student entity.StudentID, id entity.OperationID) (entity.Goal, error) {
	return s.repo.GoalOperation(ctx, student, id)
}

func (s *Service) UpdateGoal(ctx context.Context, cmd entity.GoalWrite) (entity.Goal, error) {
	var goal entity.Goal
	err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		current, err := s.repo.LockExecution(ctx, cmd.StudentID)
		if err != nil {
			return err
		}
		goal, err = s.repo.GoalOperation(ctx, cmd.StudentID, cmd.OperationID)
		if err == nil {
			if goal.CategoryID != cmd.CategoryID || goal.OriginalText != cmd.OriginalText {
				return entity.ErrConflict
			}
			return nil
		}
		if !errors.Is(err, entity.ErrNotFound) {
			return err
		}
		if !current.Authorizes(cmd.Execution, time.Now()) {
			return entity.ErrForbidden
		}
		goal, err = s.repo.SaveGoal(ctx, cmd)
		return err
	})
	if err != nil {
		return entity.Goal{}, err
	}
	return goal, nil
}

func (s *Service) GetProfileOperationResult(ctx context.Context, student entity.StudentID, id entity.OperationID) (entity.Profile, error) {
	var op entity.ProfileOperation
	err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		// Wait for an in-flight write before reporting an operation as absent.
		active, err := s.repo.LockStudentForTurn(ctx, student)
		if err != nil {
			return err
		}
		if !active {
			return entity.ErrNotFound
		}
		op, err = s.repo.ProfileOperation(ctx, student, id)
		return err
	})
	return op.Profile, err
}

func (s *Service) UpdateProfile(ctx context.Context, cmd entity.ProfileWrite) (entity.Profile, error) {
	var result entity.Profile
	err := s.tx.WithinTransaction(ctx, func(ctx context.Context) error {
		current, err := s.repo.LockExecution(ctx, cmd.StudentID)
		if err != nil {
			return err
		}
		op, err := s.repo.ProfileOperation(ctx, cmd.StudentID, cmd.OperationID)
		if err == nil {
			if !reflect.DeepEqual(op.Changes, cmd.Changes) {
				return entity.ErrConflict
			}
			result = op.Profile
			return nil
		}
		if !errors.Is(err, entity.ErrNotFound) {
			return err
		}
		if !current.Authorizes(cmd.Execution, time.Now()) {
			return entity.ErrForbidden
		}
		result, err = s.repo.SaveProfile(ctx, cmd)
		return err
	})
	if err != nil {
		return entity.Profile{}, err
	}
	return result, nil
}

func (s *Service) LockExecution(ctx context.Context, id entity.StudentID) (entity.Execution, error) {
	return s.repo.LockExecution(ctx, id)
}
