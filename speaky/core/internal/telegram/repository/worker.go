package repository

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"strconv"
	"time"

	"github.com/riverqueue/river"
	"github.com/riverqueue/river/riverdriver/riverdatabasesql"
	"github.com/riverqueue/river/rivertype"
	"github.com/sqlc-dev/pqtype"

	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/repository/generated"
)

type FreezeArgs struct {
	TurnID int64 `json:"turn_id"`
}

func (FreezeArgs) Kind() string { return "telegram_freeze" }

type Store struct {
	river.WorkerDefaults[FreezeArgs]
	db       *sql.DB
	students Students
	now      func() time.Time
	client   *river.Client[*sql.Tx]
}

func New(db *sql.DB, students Students, now func() time.Time, middleware ...rivertype.Middleware) (*Store, error) {
	s := &Store{db: db, students: students, now: now}
	workers := river.NewWorkers()
	river.AddWorker(workers, s)
	client, err := river.NewClient(riverdatabasesql.New(db), &river.Config{
		Schema:     "core",
		PollOnly:   true,
		Workers:    workers,
		Middleware: middleware,
		Queues:     map[string]river.QueueConfig{"telegram": {MaxWorkers: 4}},
	})
	if err != nil {
		return nil, err
	}
	s.client = client
	return s, nil
}

func (s *Store) enqueue(ctx context.Context, tx *sql.Tx, id int64) error {
	job, err := s.client.InsertTx(ctx, tx, FreezeArgs{TurnID: id}, &river.InsertOpts{Queue: "telegram", MaxAttempts: 1})
	if err != nil {
		return err
	}
	return generated.New(tx).AssignJob(ctx, generated.AssignJobParams{ID: id, JobID: number(job.Job.ID)})
}

func (s *Store) Work(ctx context.Context, job *river.Job[FreezeArgs]) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	q := generated.New(tx)
	turn, err := q.LockPending(ctx, job.Args.TurnID)
	if errors.Is(err, sql.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	if turn.JobID != number(job.ID) {
		return river.JobCancel(errors.New("ownership transferred"))
	}
	cancelled, err := s.cancelIfDeleting(ctx, tx, turn)
	if err != nil {
		return err
	}
	if cancelled {
		return river.JobCancel(errDeleting)
	}
	if wait := turn.DueAt.Sub(s.now()); wait > 0 {
		return river.JobSnooze(wait)
	}
	blocked, err := q.Blocked(ctx, generated.BlockedParams{StudentID: turn.StudentID, ID: turn.ID})
	if err != nil {
		return err
	}
	if blocked {
		return river.JobSnooze(time.Second)
	}
	rows, err := q.Sources(ctx, number(turn.ID))
	if err != nil {
		return err
	}
	messages := make([]entity.Message, len(rows))
	for i, r := range rows {
		messages[i] = entity.Message{UpdateID: strconv.FormatInt(r.UpdateID, 10), MessageID: strconv.FormatInt(r.MessageID, 10), Text: r.Body}
	}
	payload, failure := entity.Freeze(turn.RequestID, turn.StudentID, turn.Kind, messages)
	if err := finish(ctx, tx, turn, payload, failure); err != nil {
		return err
	}
	return failure
}

var errDeleting = errors.New("student pending deletion")

func (s *Store) cancelIfDeleting(ctx context.Context, tx *sql.Tx, turn generated.CoreTelegramTurn) (bool, error) {
	active, err := s.students.LockForTurn(ctx, tx, students.StudentID(turn.StudentID))
	if err != nil || active {
		return false, err
	}
	return true, finish(ctx, tx, turn, nil, errDeleting)
}

func finish(ctx context.Context, tx *sql.Tx, turn generated.CoreTelegramTurn, payload json.RawMessage, failure error) error {
	outcome := generated.FinishParams{ID: turn.ID, JobID: turn.JobID}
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
	return tx.Commit()
}

func (s *Store) Frozen(ctx context.Context, studentID string) ([]json.RawMessage, error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback() }()
	active, err := s.students.LockForTurn(ctx, tx, students.StudentID(studentID))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil || !active {
		return nil, err
	}
	rows, err := generated.New(tx).Frozen(ctx, studentID)
	if err != nil {
		return nil, err
	}
	if err = tx.Commit(); err != nil {
		return nil, err
	}
	turns := make([]json.RawMessage, len(rows))
	for i, r := range rows {
		turns[i] = r.RawMessage
	}
	return turns, nil
}
