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
	active, err := s.students.LockForTurn(ctx, tx, students.StudentID(turn.StudentID))
	if err != nil {
		return err
	}
	if !active {
		return finish(ctx, tx, job, nil, river.JobCancel(errors.New("student pending deletion")))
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
	return finish(ctx, tx, job, payload, failure)
}

func finish(ctx context.Context, tx *sql.Tx, job *river.Job[FreezeArgs], payload json.RawMessage, failure error) error {
	outcome := generated.FinishParams{ID: job.Args.TurnID, JobID: number(job.ID)}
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
	if err = tx.Commit(); err != nil {
		return err
	}
	return failure
}

func (s *Store) Frozen(ctx context.Context, studentID string) ([]json.RawMessage, error) {
	rows, err := generated.New(s.db).Frozen(ctx, studentID)
	if err != nil {
		return nil, err
	}
	turns := make([]json.RawMessage, len(rows))
	for i, r := range rows {
		turns[i] = r.RawMessage
	}
	return turns, nil
}
