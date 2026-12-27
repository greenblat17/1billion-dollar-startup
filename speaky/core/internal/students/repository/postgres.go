package repository

import (
	"context"
	"database/sql"
	"errors"
	"fmt"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/repository/generated"
)

type Postgres struct {
	db      *sql.DB
	queries *generated.Queries
}

func NewPostgres(db *sql.DB) *Postgres { return &Postgres{db: db, queries: generated.New(db)} }

func InTransaction(tx *sql.Tx) *Postgres { return &Postgres{queries: generated.New(tx)} }

func (p *Postgres) LockStudentForTurn(ctx context.Context, id entity.StudentID) (bool, error) {
	return p.queries.LockStudentForTurn(ctx, string(id))
}

func (p *Postgres) FindStudent(ctx context.Context, userID int64) (entity.StudentID, error) {
	id, err := findStudent(ctx, p.queries, userID)
	return entity.StudentID(id), err
}

func (p *Postgres) RegisterStudent(ctx context.Context, userID int64) (entity.StudentID, error) {
	if p.db == nil {
		return register(ctx, p.queries, userID)
	}
	tx, err := p.db.BeginTx(ctx, &sql.TxOptions{Isolation: sql.LevelReadCommitted})
	if err != nil {
		return "", fmt.Errorf("begin registration: %w", err)
	}
	defer func() { _ = tx.Rollback() }()

	id, err := register(ctx, generated.New(tx), userID)
	if err != nil {
		return "", err
	}
	if err := tx.Commit(); err != nil {
		return "", fmt.Errorf("commit registration: %w", err)
	}
	return id, nil
}

func register(ctx context.Context, q *generated.Queries, userID int64) (entity.StudentID, error) {
	if err := q.CreateIfAbsent(ctx, userID); err != nil {
		return "", fmt.Errorf("register student: %w", err)
	}
	// A separate statement sees the winner of a concurrent insert under READ COMMITTED.
	id, err := findStudent(ctx, q, userID)
	if err != nil {
		return "", fmt.Errorf("find registered student: %w", err)
	}
	return entity.StudentID(id), nil
}

func findStudent(ctx context.Context, q *generated.Queries, userID int64) (string, error) {
	id, err := q.FindStudent(ctx, userID)
	if errors.Is(err, sql.ErrNoRows) {
		return "", entity.ErrNotFound
	}
	return id, err
}

func (p *Postgres) ReadContext(ctx context.Context, id entity.StudentID) (entity.StudentContext, error) {
	row, err := p.queries.ReadContext(ctx, string(id))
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
