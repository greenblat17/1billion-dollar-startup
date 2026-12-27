package service

import (
	"context"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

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
