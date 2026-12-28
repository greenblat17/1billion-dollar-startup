package repository

import (
	"context"
	"database/sql"
	"errors"
	"time"

	"github.com/riverqueue/river/rivertype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/repository/generated"
)

func (s *Store) Run(ctx context.Context) error {
	if err := s.recoverPending(ctx, true); err != nil {
		return err
	}
	if err := s.client.Start(ctx); err != nil {
		return err
	}
	defer func() { _ = s.client.Stop(context.Background()) }()
	sweep := time.NewTicker(time.Minute)
	defer sweep.Stop()
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-sweep.C:
			if err := s.recoverPending(ctx, false); err != nil {
				return err
			}
		}
	}
}

func (s *Store) recoverPending(ctx context.Context, startup bool) error {
	ids, err := generated.New(s.db).Pending(ctx)
	if err != nil {
		return err
	}
	for _, id := range ids {
		if err = s.recoverTurn(ctx, id, startup); err != nil {
			return err
		}
	}
	return nil
}

func (s *Store) recoverTurn(ctx context.Context, id int64, startup bool) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	turn, err := generated.New(tx).LockPending(ctx, id)
	if errors.Is(err, sql.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	job, err := s.client.JobGetTx(ctx, tx, turn.JobID.Int64)
	if err != nil && !errors.Is(err, rivertype.ErrNotFound) {
		return err
	}
	if err == nil {
		switch job.State {
		case rivertype.JobStateAvailable, rivertype.JobStateScheduled:
			return nil
		case rivertype.JobStateRunning:
			if !startup {
				return nil
			}
		}
	}
	cancelled, err := s.cancelIfDeleting(ctx, tx, turn)
	if err != nil || cancelled {
		return err
	}
	if err = s.enqueue(ctx, tx, id); err != nil {
		return err
	}
	return tx.Commit()
}
