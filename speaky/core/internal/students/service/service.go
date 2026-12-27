package service

import (
	"context"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type Repository interface {
	FindStudent(context.Context, int64) (entity.StudentID, error)
	RegisterStudent(context.Context, int64) (entity.StudentID, error)
	ReadContext(context.Context, entity.StudentID) (entity.StudentContext, error)
}

type Service struct{ repo Repository }

func New(repo Repository) *Service { return &Service{repo: repo} }

func (s *Service) ResolveStudent(ctx context.Context, update dto.TelegramUpdate) (entity.StudentID, error) {
	userID := update.VerifiedUserID
	if userID <= 0 || userID != update.SenderID {
		return "", entity.ErrUntrustedIdentity
	}
	if update.IsStart {
		return s.repo.RegisterStudent(ctx, userID)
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
