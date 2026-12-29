package repository

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"time"

	"github.com/riverqueue/river"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/repository/generated"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type Postgres struct {
	pool *sql.DB
	jobs *river.Client[*sql.Tx]
}

func NewPostgres(pool *sql.DB, jobs *river.Client[*sql.Tx]) *Postgres {
	return &Postgres{pool: pool, jobs: jobs}
}

func (p *Postgres) CurrentTrial(ctx context.Context, id students.StudentID) (entity.Trial, error) {
	row, err := generated.New(p.pool).ReadCurrentTrial(ctx, string(id))
	if errors.Is(err, sql.ErrNoRows) {
		return entity.Trial{}, students.ErrNotFound
	}
	if err != nil {
		return entity.Trial{}, fmt.Errorf("read current trial: %w", err)
	}
	return entity.Trial{ID: entity.LessonID(row.ID), Status: row.Status, Schedule: entity.Schedule{
		StartsAt: row.StartsAt.UTC(), Timezone: row.Timezone, DurationMinutes: row.DurationMinutes,
	}}, nil
}

func (p *Postgres) TrialOperation(ctx context.Context, id students.StudentID, op students.OperationID) (entity.Trial, error) {
	q := generated.New(p.pool)
	if tx := db.Transaction(ctx, p.pool); tx != nil {
		q = q.WithTx(tx)
	}
	row, err := q.ReadTrialOperation(ctx, string(op))
	if errors.Is(err, sql.ErrNoRows) {
		return entity.Trial{}, students.ErrNotFound
	}
	if err != nil {
		return entity.Trial{}, fmt.Errorf("read trial operation: %w", err)
	}
	if row.StudentID != string(id) {
		return entity.Trial{}, students.ErrIdentityMismatch
	}
	return entity.Trial{ID: entity.LessonID(row.LessonID), Status: "scheduled", Schedule: entity.Schedule{
		StartsAt: row.StartsAt.UTC(), Timezone: row.Timezone, DurationMinutes: row.DurationMinutes,
	}}, nil
}

func (p *Postgres) CheckConflicts(ctx context.Context, id students.StudentID, schedule entity.Schedule) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	row, err := generated.New(tx).TrialConflicts(ctx, generated.TrialConflictsParams{
		StudentID: string(id), StartsAt: schedule.StartsAt, DurationMinutes: schedule.DurationMinutes,
	})
	if err != nil {
		return fmt.Errorf("check trial conflicts: %w", err)
	}
	if row.Used {
		return entity.ErrTrialUsed
	}
	if row.Booked {
		return entity.ErrLessonConflict
	}
	return nil
}

type reminder struct {
	LessonID string    `json:"lesson_id"`
	StartsAt time.Time `json:"starts_at"`
	RemindAt time.Time `json:"remind_at"`
}

func (reminder) Kind() string { return "lesson_reminder" }

func (p *Postgres) SaveTrial(ctx context.Context, id students.StudentID, op students.OperationID, schedule entity.Schedule, reminders []time.Time) (entity.LessonID, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return "", err
	}
	q := generated.New(tx)
	lessonID, err := q.CreateTrial(ctx, generated.CreateTrialParams{
		StudentID: string(id), StartsAt: schedule.StartsAt, Timezone: schedule.Timezone, DurationMinutes: schedule.DurationMinutes,
	})
	if errors.Is(err, sql.ErrNoRows) {
		return "", entity.ErrLessonConflict
	}
	if err != nil {
		return "", fmt.Errorf("create trial: %w", err)
	}
	count, err := q.RecordTrial(ctx, generated.RecordTrialParams{OperationID: string(op), ID: lessonID})
	if err != nil {
		return "", fmt.Errorf("record trial: %w", err)
	}
	if count == 0 {
		return "", students.ErrIdentityMismatch
	}
	for _, at := range reminders {
		args := reminder{LessonID: lessonID, StartsAt: schedule.StartsAt, RemindAt: at}
		if _, err := p.jobs.InsertTx(ctx, tx, args, &river.InsertOpts{Queue: "lesson_reminders", ScheduledAt: at}); err != nil {
			return "", fmt.Errorf("schedule lesson reminder: %w", err)
		}
	}
	return entity.LessonID(lessonID), nil
}
