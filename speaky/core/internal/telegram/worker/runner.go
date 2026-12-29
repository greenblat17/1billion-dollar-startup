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
	client     Client
	service    *service.Service
	dispatcher *service.Dispatcher
}

func NewRunner(client Client, svc *service.Service, dispatcher *service.Dispatcher) *Runner {
	return &Runner{client: client, service: svc, dispatcher: dispatcher}
}

func (w *Runner) Run(ctx context.Context) (err error) {
	if err := w.recover(ctx, true); err != nil {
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
			if err := w.recover(ctx, false); err != nil {
				return err
			}
		}
	}
}

func (w *Runner) recover(ctx context.Context, startup bool) error {
	if err := w.service.RecoverPending(ctx, startup); err != nil {
		return err
	}
	if w.dispatcher != nil {
		return w.dispatcher.Recover(ctx, startup)
	}
	return nil
}
