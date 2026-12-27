package service

import (
	"context"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type Repository interface {
	FindStudent(context.Context, int64) (entity.StudentID, error)
	RegisterStudent(context.Context, int64) (entity.StudentID, error)
	ReadContext(context.Context, entity.StudentID) (entity.StudentContext, error)
}

type Service struct{ repo Repository }

func New(repo Repository) *Service { return &Service{repo: repo} }

// VerifiedUserID comes from authenticated ingress, independently of the claimed sender.
type TelegramUpdate struct {
	VerifiedUserID int64
	SenderID       int64
	IsStart        bool
}

func (s *Service) ResolveStudent(ctx context.Context, update TelegramUpdate) (entity.StudentID, error) {
	userID := update.VerifiedUserID
	if userID <= 0 || userID != update.SenderID {
		return "", entity.ErrUntrustedIdentity
	}
	if update.IsStart {
		return s.repo.RegisterStudent(ctx, userID)
	}
	return s.repo.FindStudent(ctx, userID)
}
