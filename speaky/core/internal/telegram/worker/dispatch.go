package worker

import (
	"context"
	"errors"
	"time"

	"github.com/riverqueue/river"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/service"
)

const (
	AgentQueue    = "telegram_agent"
	DeliveryQueue = "telegram_delivery"
)

type DispatchArgs entity.Dispatch

func (DispatchArgs) Kind() string { return "telegram_dispatch" }

type Dispatch struct {
	river.WorkerDefaults[DispatchArgs]
	Service    *service.Dispatcher
	JobTimeout time.Duration
}

func (w *Dispatch) Timeout(*river.Job[DispatchArgs]) time.Duration { return w.JobTimeout }

func (w *Dispatch) Work(ctx context.Context, job *river.Job[DispatchArgs]) error {
	err := w.Service.Run(ctx, entity.Task{Dispatch: entity.Dispatch(job.Args), JobID: entity.JobID(job.ID)})
	if errors.Is(err, entity.ErrSuperseded) || errors.Is(err, service.ErrDeleting) {
		return river.JobCancel(err)
	}
	if service.ShouldWait(err) {
		return river.JobSnooze(time.Second)
	}
	return err
}
