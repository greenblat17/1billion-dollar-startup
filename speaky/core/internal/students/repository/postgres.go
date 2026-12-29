package repository

import (
	"context"
	"database/sql"
	"encoding/json"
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
	profile := entity.Profile{
		SelfReportedCEFR: optionalText(row.SelfReportedCefr),
		Experience:       optionalText(row.Experience), PreferredAddress: optionalText(row.PreferredAddress),
		DesiredResult: optionalText(row.DesiredResult), Deadline: optionalText(row.Deadline),
		Availability: optionalText(row.Availability),
	}
	if err := json.Unmarshal(row.SelfReportedSkills, &profile.SelfReportedSkills); err != nil {
		return entity.StudentContext{}, fmt.Errorf("decode self-reported skills: %w", err)
	}
	result := entity.StudentContext{
		StudentID: entity.StudentID(row.ID), CurrentCEFR: optionalText(row.CurrentCefr), Profile: profile,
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

func (p *Postgres) LockExecution(ctx context.Context, id entity.StudentID) (entity.Execution, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return entity.Execution{}, err
	}
	row, err := generated.New(tx).LockExecution(ctx, string(id))
	if errors.Is(err, sql.ErrNoRows) {
		return entity.Execution{}, entity.ErrNotFound
	}
	if err != nil {
		return entity.Execution{}, fmt.Errorf("lock execution: %w", err)
	}
	return entity.Execution{ID: entity.ExecutionID(row.ExecutionID.String), Epoch: row.ExecutionEpoch.Int64, Deadline: row.LeaseExpiresAt.Time.UTC()}, nil
}

func (p *Postgres) ExecutionOperation(ctx context.Context, id entity.OperationID) (entity.ExecutionCommand, error) {
	row, err := p.queries(ctx).ReadExecutionOperation(ctx, string(id))
	if errors.Is(err, sql.ErrNoRows) {
		return entity.ExecutionCommand{}, entity.ErrNotFound
	}
	if err != nil {
		return entity.ExecutionCommand{}, fmt.Errorf("read execution operation: %w", err)
	}
	return entity.ExecutionCommand{
		StudentID: entity.StudentID(row.StudentID), OperationID: id, Action: entity.Action(row.Action),
		Execution: entity.Execution{ID: entity.ExecutionID(row.ExecutionID), Epoch: row.ExecutionEpoch, Deadline: row.LeaseExpiresAt.UTC()},
	}, nil
}

func (p *Postgres) SaveExecution(ctx context.Context, cmd entity.ExecutionCommand, next entity.Execution) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	q := generated.New(tx)
	count, err := q.RecordExecution(ctx, generated.RecordExecutionParams{
		OperationID: string(cmd.OperationID), StudentID: string(cmd.StudentID), Action: string(cmd.Action),
		ExecutionID: string(cmd.Execution.ID), ExecutionEpoch: cmd.Execution.Epoch, LeaseExpiresAt: cmd.Execution.Deadline,
	})
	if err != nil {
		return fmt.Errorf("record execution operation: %w", err)
	}
	if count == 0 {
		return entity.ErrIdentityMismatch
	}
	return q.SetExecution(ctx, generated.SetExecutionParams{
		ID: string(cmd.StudentID), ExecutionID: sql.NullString{String: string(next.ID), Valid: true},
		ExecutionEpoch: sql.NullInt64{Int64: next.Epoch, Valid: true}, LeaseExpiresAt: sql.NullTime{Time: next.Deadline, Valid: true},
	})
}

func (p *Postgres) GoalOperation(ctx context.Context, student entity.StudentID, id entity.OperationID) (entity.Goal, error) {
	row, err := p.queries(ctx).ReadGoalOperation(ctx, string(id))
	if errors.Is(err, sql.ErrNoRows) {
		return entity.Goal{}, entity.ErrNotFound
	}
	if err != nil {
		return entity.Goal{}, fmt.Errorf("read goal operation: %w", err)
	}
	if row.StudentID != string(student) {
		return entity.Goal{}, entity.ErrIdentityMismatch
	}
	return entity.Goal{GoalID: row.GoalID, CategoryID: row.CategoryID, OriginalText: row.OriginalText}, nil
}

func (p *Postgres) SaveGoal(ctx context.Context, cmd entity.GoalWrite) (entity.Goal, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return entity.Goal{}, err
	}
	q := generated.New(tx)
	id, err := q.UpsertGoal(ctx, generated.UpsertGoalParams{
		StudentID: string(cmd.StudentID), CategoryID: cmd.CategoryID, OriginalText: cmd.OriginalText,
	})
	if err != nil {
		return entity.Goal{}, fmt.Errorf("upsert goal: %w", err)
	}
	count, err := q.RecordGoal(ctx, generated.RecordGoalParams{
		OperationID: string(cmd.OperationID), StudentID: string(cmd.StudentID), GoalID: id, CategoryID: cmd.CategoryID, OriginalText: cmd.OriginalText,
	})
	if err != nil {
		return entity.Goal{}, fmt.Errorf("record goal operation: %w", err)
	}
	if count == 0 {
		return entity.Goal{}, entity.ErrIdentityMismatch
	}
	return entity.Goal{GoalID: id, CategoryID: cmd.CategoryID, OriginalText: cmd.OriginalText}, nil
}
