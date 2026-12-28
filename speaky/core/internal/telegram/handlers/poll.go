package handlers

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/handlers/botapi"
)

type Poller struct {
	client *botapi.Client
	offset int64
	accept func(context.Context, entity.Update) error
}

func NewPoller(token string, timeout time.Duration, transport http.RoundTripper, accept func(context.Context, entity.Update) error) (*Poller, error) {
	client, err := botapi.New(token, timeout, transport)
	if err != nil {
		return nil, err
	}
	return &Poller{client: client, accept: accept}, nil
}

func (p *Poller) Poll(ctx context.Context) error {
	updates, err := p.client.GetUpdates(ctx, p.offset)
	if err != nil {
		return err
	}
	// An offset acknowledges the previous poll. Telegram can restart numbering after a week of inactivity.
	p.offset = 0
	for i, u := range updates {
		if u.UpdateID <= 0 || i > 0 && u.UpdateID <= updates[i-1].UpdateID {
			return errors.New("unexpected update sequence")
		}
	}
	for _, u := range updates {
		if err := p.accept(ctx, u); err != nil {
			return &intakeError{cause: err}
		}
		p.offset = int64(u.UpdateID) + 1
	}
	return nil
}

func (p *Poller) Run(ctx context.Context) error {
	for ctx.Err() == nil {
		if err := p.Poll(ctx); err != nil && ctx.Err() == nil {
			slog.Error("Telegram poll failed", "error", err)
			select {
			case <-ctx.Done():
				return nil
			case <-time.After(time.Second):
			}
		}
	}
	return nil
}
