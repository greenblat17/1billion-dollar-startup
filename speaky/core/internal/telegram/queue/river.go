package queue

import (
	"context"
	"errors"

	"github.com/riverqueue/river"
	"github.com/riverqueue/river/rivertype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/worker"
)

type River[Tx any] struct {
	client *river.Client[Tx]
}

func New[Tx any](client *river.Client[Tx]) *River[Tx] {
	return &River[Tx]{client: client}
}

func (j *River[Tx]) Insert(ctx context.Context, tx Tx, id entity.TurnID) (entity.JobID, error) {
	job, err := j.client.InsertTx(ctx, tx, worker.FreezeArgs{TurnID: id}, &river.InsertOpts{Queue: worker.Queue, MaxAttempts: 1})
	if err != nil {
		return 0, err
	}
	return entity.JobID(job.Job.ID), nil
}

func (j *River[Tx]) NeedsReplacement(ctx context.Context, tx Tx, id entity.JobID, startup bool) (bool, error) {
	job, err := j.client.JobGetTx(ctx, tx, int64(id))
	if errors.Is(err, rivertype.ErrNotFound) {
		return true, nil
	}
	if err != nil {
		return false, err
	}
	switch job.State {
	case rivertype.JobStateAvailable, rivertype.JobStateScheduled:
		return false, nil
	case rivertype.JobStateRunning:
		return startup, nil
	default:
		return true, nil
	}
}

func (j *River[Tx]) Dispatch(ctx context.Context, tx Tx, d entity.Dispatch) (entity.JobID, error) {
	queue := worker.AgentQueue
	if d.DeliveryID != "" {
		queue = worker.DeliveryQueue
	}
	job, err := j.client.InsertTx(ctx, tx, worker.DispatchArgs(d), &river.InsertOpts{Queue: queue, MaxAttempts: 1})
	if err != nil {
		return 0, err
	}
	return entity.JobID(job.Job.ID), nil
}
