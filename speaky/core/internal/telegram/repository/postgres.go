package repository

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"time"

	"github.com/sqlc-dev/pqtype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/repository/generated"
)

type Jobs interface {
	Dispatch(context.Context, *sql.Tx, entity.Dispatch) (entity.JobID, error)
	Insert(context.Context, *sql.Tx, entity.TurnID) (entity.JobID, error)
	NeedsReplacement(context.Context, *sql.Tx, entity.JobID, bool) (bool, error)
}

type Postgres struct {
	pool *sql.DB
	jobs Jobs
}

func NewPostgres(pool *sql.DB, jobs Jobs) *Postgres {
	return &Postgres{pool: pool, jobs: jobs}
}

func (p *Postgres) Pending(ctx context.Context) ([]entity.TurnID, error) {
	queries := generated.New(p.pool)
	if tx := db.Transaction(ctx, p.pool); tx != nil {
		queries = queries.WithTx(tx)
	}
	rows, err := queries.Pending(ctx)
	if err != nil {
		return nil, err
	}
	ids := make([]entity.TurnID, len(rows))
	for i, id := range rows {
		ids[i] = entity.TurnID(id)
	}
	return ids, nil
}

func (p *Postgres) LockChat(ctx context.Context, id entity.ChatID) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	return generated.New(tx).LockChat(ctx, int64(id))
}

func (p *Postgres) RecordReceipt(ctx context.Context, u entity.Update, now time.Time) (int64, bool, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return 0, false, err
	}
	seq, err := generated.New(tx).RecordReceipt(ctx, generated.RecordReceiptParams{
		BotID:      int64(u.BotID),
		UpdateID:   int64(u.UpdateID),
		ReceivedAt: now,
	})
	if errors.Is(err, sql.ErrNoRows) {
		return 0, false, nil
	}
	return seq, err == nil, err
}

func turnFromRow(row generated.CoreTelegramTurn) *entity.Turn {
	return &entity.Turn{
		ID:        entity.TurnID(row.ID),
		JobID:     entity.JobID(row.JobID.Int64),
		RequestID: row.RequestID,
		Kind:      entity.Kind(row.Kind),
		OpenedAt:  row.OpenedAt,
		DueAt:     row.DueAt,
	}
}

func (p *Postgres) Latest(ctx context.Context, student students.StudentID) (*entity.Turn, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return nil, err
	}
	row, err := generated.New(tx).Latest(ctx, string(student))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if row.Payload.Valid || row.Failure.Valid {
		return nil, nil
	}
	return turnFromRow(row), nil
}

func validInt64(id int64) sql.NullInt64 { return sql.NullInt64{Int64: id, Valid: true} }

func (p *Postgres) SaveUpdate(ctx context.Context, student students.StudentID, u entity.Update, seq int64, plan entity.TurnPlan) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	queries := generated.New(tx)
	id := int64(plan.Extend)
	if id != 0 {
		if err := queries.Extend(ctx, generated.ExtendParams{ID: id, DueAt: plan.DueAt}); err != nil {
			return err
		}
	} else {
		id, err = queries.OpenTurn(ctx, generated.OpenTurnParams{
			StudentID: string(student),
			Kind:      string(plan.Kind),
			OpenedAt:  plan.OpenedAt,
			DueAt:     plan.DueAt,
		})
		if err != nil {
			return err
		}
		if err := p.Enqueue(ctx, entity.TurnID(id)); err != nil {
			return err
		}
	}
	return queries.AttachUpdate(ctx, generated.AttachUpdateParams{
		TurnID:    validInt64(id),
		Seq:       seq,
		ChatID:    int64(u.ChatID),
		MessageID: int64(u.MessageID),
		Body:      u.Text,
	})
}

func (p *Postgres) Enqueue(ctx context.Context, id entity.TurnID) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	job, err := p.jobs.Insert(ctx, tx, id)
	if err != nil {
		return err
	}
	return generated.New(tx).AssignJob(ctx, generated.AssignJobParams{ID: int64(id), JobID: validInt64(int64(job))})
}

func (p *Postgres) NeedsReplacement(ctx context.Context, id entity.JobID, startup bool) (bool, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return false, err
	}
	return p.jobs.NeedsReplacement(ctx, tx, id, startup)
}

func (p *Postgres) LockPending(ctx context.Context, id entity.TurnID) (*entity.Turn, students.StudentID, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return nil, "", err
	}
	row, err := generated.New(tx).LockPending(ctx, int64(id))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, "", nil
	}
	if err != nil {
		return nil, "", err
	}
	return turnFromRow(row), students.StudentID(row.StudentID), nil
}

func (p *Postgres) Blocked(ctx context.Context, student students.StudentID, id entity.TurnID) (bool, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return false, err
	}
	return generated.New(tx).Blocked(ctx, generated.BlockedParams{StudentID: string(student), ID: int64(id)})
}

func (p *Postgres) Sources(ctx context.Context, id entity.TurnID) ([]entity.Message, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return nil, err
	}
	rows, err := generated.New(tx).Sources(ctx, validInt64(int64(id)))
	if err != nil {
		return nil, err
	}
	messages := make([]entity.Message, len(rows))
	for i, r := range rows {
		messages[i] = entity.Message{
			UpdateID:  entity.UpdateID(r.UpdateID),
			MessageID: entity.MessageID(r.MessageID),
			Text:      r.Body,
		}
	}
	return messages, nil
}

func (p *Postgres) Finish(ctx context.Context, turn entity.Turn, payload json.RawMessage, failure error) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	outcome := generated.FinishParams{ID: int64(turn.ID), JobID: validInt64(int64(turn.JobID))}
	if failure != nil {
		outcome.Failure = sql.NullString{String: failure.Error(), Valid: true}
	} else {
		outcome.Payload = pqtype.NullRawMessage{RawMessage: payload, Valid: true}
	}
	n, err := generated.New(tx).Finish(ctx, outcome)
	if err != nil {
		return err
	}
	if n != 1 {
		return errors.New("lost ownership")
	}
	if failure != nil {
		return nil
	}
	job, err := p.jobs.Dispatch(ctx, tx, entity.Dispatch{TurnID: turn.ID})
	if err != nil {
		return err
	}
	return generated.New(tx).CreateResponse(ctx, generated.CreateResponseParams{TurnID: int64(turn.ID), JobID: validInt64(int64(job))})

}

func (p *Postgres) Frozen(ctx context.Context, student students.StudentID) ([]json.RawMessage, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return nil, err
	}
	rows, err := generated.New(tx).Frozen(ctx, string(student))
	if err != nil {
		return nil, err
	}
	turns := make([]json.RawMessage, len(rows))
	for i, r := range rows {
		turns[i] = r.RawMessage
	}
	return turns, nil
}
