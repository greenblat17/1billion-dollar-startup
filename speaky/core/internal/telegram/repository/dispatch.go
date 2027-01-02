package repository

import (
	"context"
	"database/sql"
	"errors"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/repository/generated"
)

func changed(n int64, err error) error {
	if err != nil {
		return err
	}
	if n != 1 {
		return entity.ErrSuperseded
	}
	return nil
}

func (p *Postgres) Unfinished(ctx context.Context) ([]entity.Task, error) {
	rows, err := generated.New(p.pool).UnfinishedDispatches(ctx)
	if err != nil {
		return nil, err
	}
	tasks := make([]entity.Task, len(rows))
	for i, r := range rows {
		tasks[i] = entity.Task{Dispatch: entity.Dispatch{TurnID: entity.TurnID(r.TurnID), DeliveryID: entity.DeliveryID(r.DeliveryID)}, JobID: entity.JobID(r.JobID.Int64)}
	}
	return tasks, nil
}

func (p *Postgres) Replace(ctx context.Context, t entity.Task) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	job, err := p.jobs.Dispatch(ctx, tx, t.Dispatch)
	if err != nil {
		return err
	}
	prev := sql.NullInt64{Int64: int64(t.JobID), Valid: t.JobID != 0}
	if t.DeliveryID == "" {
		return changed(generated.New(tx).ReplaceResponseJob(ctx, generated.ReplaceResponseJobParams{
			TurnID:      int64(t.TurnID),
			JobID:       validInt64(int64(job)),
			PreviousJob: prev,
		}))
	}
	return changed(generated.New(tx).ReplaceDeliveryJob(ctx, generated.ReplaceDeliveryJobParams{
		DeliveryID:  string(t.DeliveryID),
		JobID:       validInt64(int64(job)),
		PreviousJob: prev,
	}))
}

func (p *Postgres) LockResponse(ctx context.Context, t entity.Task) (entity.Submission, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return entity.Submission{}, err
	}
	r, err := generated.New(tx).LockResponse(ctx, generated.LockResponseParams{
		TurnID: int64(t.TurnID),
		JobID:  validInt64(int64(t.JobID)),
	})
	if errors.Is(err, sql.ErrNoRows) {
		return entity.Submission{}, entity.ErrSuperseded
	}
	return entity.Submission{
		Request:  entity.Request{StudentID: r.StudentID, RequestID: r.RequestID, Payload: r.Payload.RawMessage, Lookup: r.Lookup},
		Attempts: r.Attempts, Blocked: r.Blocked,
	}, err
}

func (p *Postgres) BeginRequest(ctx context.Context, id entity.TurnID) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	return generated.New(tx).BeginRequest(ctx, int64(id))
}

func (p *Postgres) RetryRequest(ctx context.Context, t entity.Task, lookup bool) error {
	return changed(generated.New(p.pool).RetryRequest(ctx, generated.RetryRequestParams{
		Lookup: lookup,
		TurnID: int64(t.TurnID),
		JobID:  validInt64(int64(t.JobID)),
	}))
}

func (p *Postgres) FinishResponse(ctx context.Context, t entity.Task, attempts int32, reply entity.Reply, failure error) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	q := generated.New(tx)
	params := generated.FinishResponseParams{
		Attempts: attempts,
		TurnID:   int64(t.TurnID),
		JobID:    validInt64(int64(t.JobID)),
	}
	if failure != nil {
		params.Failure = sql.NullString{String: failure.Error(), Valid: true}
	} else {
		params.AgentTurnID = sql.NullString{String: string(reply.TurnID), Valid: true}
	}
	if err := changed(q.FinishResponse(ctx, params)); err != nil {
		return err
	}
	for i, m := range reply.Messages {
		if err := p.enqueueDelivery(ctx, tx, generated.AddDeliveryParams{
			TurnID:        int64(t.TurnID),
			PositionIndex: int32(i),
			MessageID:     sql.NullString{String: string(m.ID), Valid: true},
			Body:          m.Text,
			WorkflowID:    m.WorkflowID,
			TrialLessonID: m.TrialLessonID,
		}); err != nil {
			return err
		}
	}
	return nil
}

func (p *Postgres) EnqueueNotice(ctx context.Context, turn entity.TurnID, body string) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	return p.enqueueDelivery(ctx, tx, generated.AddDeliveryParams{TurnID: int64(turn), Body: body})
}

func (p *Postgres) enqueueDelivery(ctx context.Context, tx *sql.Tx, params generated.AddDeliveryParams) error {
	id, err := generated.New(tx).AddDelivery(ctx, params)
	if err != nil {
		return err
	}
	return p.Replace(ctx, entity.Task{Dispatch: entity.Dispatch{TurnID: entity.TurnID(params.TurnID), DeliveryID: entity.DeliveryID(id)}})
}

func (p *Postgres) LockDelivery(ctx context.Context, t entity.Task) (entity.Delivery, error) {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return entity.Delivery{}, err
	}
	r, err := generated.New(tx).LockDelivery(ctx, generated.LockDeliveryParams{
		DeliveryID: string(t.DeliveryID),
		JobID:      validInt64(int64(t.JobID)),
	})
	if errors.Is(err, sql.ErrNoRows) {
		return entity.Delivery{}, entity.ErrSuperseded
	}
	return entity.Delivery{
		Receipt: entity.Receipt{
			StudentID: r.StudentID, RequestID: r.RequestID,
			TurnID: entity.AgentTurnID(r.AgentTurnID.String), DeliveryID: t.DeliveryID,
			MessageID: entity.AgentMessageID(r.MessageID.String), WorkflowID: r.WorkflowID,
			Result: entity.Result{Outcome: entity.Outcome(r.Outcome.String), ExternalID: r.ExternalID},
		},
		TrialLessonID: r.TrialLessonID.String, ChatID: entity.ChatID(r.ChatID), BotID: entity.BotID(r.BotID), Text: r.Body, PositionIndex: r.PositionIndex,
		ReservedUntil: r.ReservedUntil.Time, Attempts: r.ReceiptAttempts, Blocked: r.Blocked,
	}, err
}

func (p *Postgres) Reserve(ctx context.Context, id entity.DeliveryID, until time.Time) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	return changed(generated.New(tx).ReserveDelivery(ctx, generated.ReserveDeliveryParams{
		DeliveryID:    string(id),
		ReservedUntil: sql.NullTime{Time: until, Valid: true},
	}))
}

func (p *Postgres) Record(ctx context.Context, d entity.Dispatch, r entity.Result) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	q := generated.New(tx)
	n, err := q.RecordDelivery(ctx, generated.RecordDeliveryParams{
		DeliveryID: string(d.DeliveryID),
		Outcome:    sql.NullString{String: string(r.Outcome), Valid: true},
		ExternalID: r.ExternalID,
	})
	if err != nil || n != 0 || r.Outcome != entity.Accepted {
		return changed(n, err)
	}
	job, err := p.jobs.Dispatch(ctx, tx, d)
	if err != nil {
		return err
	}
	return changed(q.ConfirmLate(ctx, generated.ConfirmLateParams{
		DeliveryID: string(d.DeliveryID),
		JobID:      validInt64(int64(job)),
		ExternalID: r.ExternalID,
	}))
}

func (p *Postgres) BeginReceipt(ctx context.Context, id entity.DeliveryID) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	return generated.New(tx).BeginReceipt(ctx, string(id))
}

func (p *Postgres) FinishReceipt(ctx context.Context, t entity.Task, status entity.ReceiptStatus) error {
	tx, err := db.RequireTransaction(ctx, p.pool)
	if err != nil {
		return err
	}
	return changed(generated.New(tx).FinishReceipt(ctx, generated.FinishReceiptParams{
		DeliveryID:    string(t.DeliveryID),
		JobID:         validInt64(int64(t.JobID)),
		ReceiptStatus: sql.NullString{String: string(status), Valid: true},
	}))
}
