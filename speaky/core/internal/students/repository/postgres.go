package repository

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"

	"github.com/sqlc-dev/pqtype"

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

func (p *Postgres) ProfileOperation(ctx context.Context, student entity.StudentID, id entity.OperationID) (entity.ProfileOperation, error) {
	row, err := p.queries(ctx).ReadProfileOperation(ctx, string(id))
	if errors.Is(err, sql.ErrNoRows) {
		return entity.ProfileOperation{}, entity.ErrNotFound
	}
	if err != nil {
		return entity.ProfileOperation{}, fmt.Errorf("read profile operation: %w", err)
	}
	if row.StudentID != string(student) {
		return entity.ProfileOperation{}, entity.ErrIdentityMismatch
	}
	var op entity.ProfileOperation
	if err := json.Unmarshal(row.Changes, &op.Changes); err != nil {
		return entity.ProfileOperation{}, fmt.Errorf("decode profile changes: %w", err)
	}
	if err := json.Unmarshal(row.Profile, &op.Profile); err != nil {
		return entity.ProfileOperation{}, fmt.Errorf("decode profile snapshot: %w", err)
	}
	return op, nil
}

func (p *Postgres) SaveProfile(ctx context.Context, cmd entity.ProfileWrite) (entity.Profile, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return entity.Profile{}, err
	}
	q := generated.New(tx)
	c := cmd.Changes
	skills, err := json.Marshal(c.SelfReportedSkills)
	if err != nil {
		return entity.Profile{}, err
	}
	err = q.UpdateProfile(ctx, generated.UpdateProfileParams{
		StudentID: string(cmd.StudentID), HasCefr: c.HasCEFR, Cefr: nullableText(c.SelfReportedCEFR),
		Skills:     pqtype.NullRawMessage{RawMessage: skills, Valid: c.SelfReportedSkills != nil},
		Experience: nullableText(c.Experience), PreferredAddress: nullableText(c.PreferredAddress),
		DesiredResult: nullableText(c.DesiredResult), Deadline: nullableText(c.Deadline),
		Availability: nullableText(c.Availability),
	})
	if err != nil {
		return entity.Profile{}, fmt.Errorf("update student profile: %w", err)
	}
	snapshot, err := p.ReadContext(ctx, cmd.StudentID)
	if err != nil {
		return entity.Profile{}, err
	}
	changes, err := json.Marshal(c)
	if err != nil {
		return entity.Profile{}, err
	}
	profile, err := json.Marshal(snapshot.Profile)
	if err != nil {
		return entity.Profile{}, err
	}
	count, err := q.RecordProfile(ctx, generated.RecordProfileParams{
		OperationID: string(cmd.OperationID), StudentID: string(cmd.StudentID), Changes: changes, Profile: profile,
	})
	if err != nil {
		return entity.Profile{}, fmt.Errorf("record profile operation: %w", err)
	}
	if count == 0 {
		return entity.Profile{}, entity.ErrIdentityMismatch
	}
	return snapshot.Profile, nil
}

func optionalText(value sql.NullString) *string {
	if !value.Valid {
		return nil
	}
	return &value.String
}

func nullableText(value *string) sql.NullString {
	if value == nil {
		return sql.NullString{}
	}
	return sql.NullString{String: *value, Valid: true}
}
