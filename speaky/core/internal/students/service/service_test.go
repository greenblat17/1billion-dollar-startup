package service

import (
	"context"
	"errors"
	"reflect"
	"testing"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type mismatchedRepository struct{ Repository }

func (mismatchedRepository) ReadContext(context.Context, entity.StudentID) (entity.StudentContext, error) {
	return entity.StudentContext{StudentID: "other"}, nil
}

func TestGetContextRejectsAnotherStudentsData(t *testing.T) {
	profile, err := New(mismatchedRepository{}, nil).GetContext(t.Context(), "requested")
	if !errors.Is(err, entity.ErrIdentityMismatch) || !reflect.DeepEqual(profile, entity.StudentContext{}) {
		t.Fatalf("unexpected profile %v, error %v", profile, err)
	}
}
