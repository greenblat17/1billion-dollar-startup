package worker

import (
	"context"
	"errors"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/service"
)

type Client interface {
	Start(context.Context) error
	Stop(context.Context) error
}

type Runner struct {
	client  Client
	service *service.Service
}

func NewRunner(client Client, svc *service.Service) *Runner {
	return &Runner{client: client, service: svc}
}

func (w *Runner) Run(ctx context.Context) (err error) {
	if err := w.service.RecoverPending(ctx, true); err != nil {
		return err
	}
	if err := w.client.Start(ctx); err != nil {
		return err
	}
	defer func() { err = errors.Join(err, w.client.Stop(context.Background())) }()
	sweep := time.NewTicker(time.Minute)
	defer sweep.Stop()
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-sweep.C:
			if err := w.service.RecoverPending(ctx, false); err != nil {
				return err
			}
		}
	}
}
