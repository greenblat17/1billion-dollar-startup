package service

import (
	"context"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type TransactionManager interface {
	WithinTransaction(context.Context, func(context.Context) error) error
}

type Repository interface {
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
