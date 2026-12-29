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
