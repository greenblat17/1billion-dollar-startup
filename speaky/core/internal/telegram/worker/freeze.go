package worker

import (
	"context"
	"errors"

	"github.com/riverqueue/river"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/service"
)

const Queue = "telegram"

type FreezeArgs struct {
	TurnID entity.TurnID `json:"turn_id"`
}

func (FreezeArgs) Kind() string { return "telegram_freeze" }

type Freeze struct {
	river.WorkerDefaults[FreezeArgs]
	service *service.Service
}

func NewFreeze(svc *service.Service) *Freeze { return &Freeze{service: svc} }

func (w *Freeze) Work(ctx context.Context, job *river.Job[FreezeArgs]) error {
	wait, err := w.service.Freeze(ctx, job.Args.TurnID, entity.JobID(job.ID))
	if errors.Is(err, service.ErrDeleting) || errors.Is(err, service.ErrOwnershipTransferred) {
		return river.JobCancel(err)
	}
	if err != nil {
		return err
	}
	if wait > 0 {
		return river.JobSnooze(wait)
	}
	return nil
}
