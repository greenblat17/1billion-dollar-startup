package repository

import (
	"context"
	"database/sql"
	"errors"
	"fmt"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/repository/generated"
)

type Postgres struct{ pool *sql.DB }

func NewPostgres(pool *sql.DB) *Postgres { return &Postgres{pool: pool} }

func (p *Postgres) queries(ctx context.Context) *generated.Queries {
	if tx := db.Transaction(ctx, p.pool); tx != nil {
		return generated.New(tx)
	}
	return generated.New(p.pool)
}

func (p *Postgres) FindStudent(ctx context.Context, userID int64) (entity.StudentID, error) {
	id, err := p.queries(ctx).FindStudent(ctx, userID)
	if errors.Is(err, sql.ErrNoRows) {
		return "", entity.ErrNotFound
	}
	return entity.StudentID(id), err
}

func (p *Postgres) ReadContext(ctx context.Context, id entity.StudentID) (entity.StudentContext, error) {
	row, err := p.queries(ctx).ReadContext(ctx, string(id))
	if errors.Is(err, sql.ErrNoRows) {
		return entity.StudentContext{}, entity.ErrNotFound
	}
	if err != nil {
		return entity.StudentContext{}, fmt.Errorf("read student context: %w", err)
	}
	result := entity.StudentContext{StudentID: entity.StudentID(row.ID)}
	if row.CurrentCefr.Valid {
		result.CurrentCEFR = &row.CurrentCefr.String
	}
	if row.GoalID.Valid {
		result.Goal = &entity.Goal{
			GoalID:       row.GoalID.String,
			CategoryID:   row.CategoryID.String,
			OriginalText: row.OriginalText.String,
		}
	}
	return result, nil
}

func (p *Postgres) LockStudentForTurn(ctx context.Context, id entity.StudentID) (bool, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return false, err
	}
	active, err := generated.New(tx).LockStudentForTurn(ctx, string(id))
	if errors.Is(err, sql.ErrNoRows) {
		return false, entity.ErrNotFound
	}
	if err != nil {
		return false, fmt.Errorf("lock student for turn: %w", err)
	}
	return active, nil
}

func (p *Postgres) RegisterStudent(ctx context.Context, userID int64) (entity.StudentID, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return "", err
	}
	if err := generated.New(tx).CreateIfAbsent(ctx, userID); err != nil {
		return "", fmt.Errorf("register student: %w", err)
	}
	// A separate statement sees the winner of a concurrent insert under READ COMMITTED.
	id, err := p.FindStudent(ctx, userID)
	if err != nil {
		return "", fmt.Errorf("find registered student: %w", err)
	}
	return id, nil
}
