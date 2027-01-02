package app

import (
	"context"
	"database/sql"
	"errors"
	"os"
	"sync"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/health"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/httpserver"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/migrations"
)

func Run(ctx context.Context, args []string) error {
	databaseURL := os.Getenv("DATABASE_URL")
	if len(args) > 1 {
		return errors.New("usage: core [migrate|poll|worker]")
	}

	pool, err := db.Open(databaseURL)
	if err != nil {
		return err
	}
	defer func() { _ = pool.Close() }()

	if len(args) == 0 {
		return runAPI(ctx, pool)
	}
	switch args[0] {
	case "migrate":
		return migrations.Up(ctx, pool)
	case "poll", "worker":
		if err := migrations.CheckReady(ctx, pool); err != nil {
			return err
		}
		deps := NewDependencies(pool)
		if args[0] == "worker" {
			runner, err := deps.NewTextWorker(os.Getenv, nil, nil)
			if err != nil {
				return err
			}
			return runner.Run(ctx)
		}
		poller, err := deps.newTelegramPoller()
		if err != nil {
			return err
		}
		return poller.Run(ctx)
	default:
		return errors.New("usage: core [migrate|poll|worker]")
	}
}

func runAPI(ctx context.Context, pool *sql.DB) error {
	deps := NewDependencies(pool)
	private, err := deps.newPrivateServer()
	if err != nil {
		return err
	}
	voice, handler, err := deps.newVoiceServer()
	if err != nil {
		return err
	}
	if handler != nil {
		work, cancel := context.WithCancel(ctx)
		var workers sync.WaitGroup
		workers.Go(func() { handler.Service.Deliver(work, handler.Timeout) })
		defer workers.Wait()
		defer cancel()
	}
	ready := health.Router(func(ctx context.Context) error { return migrations.CheckReady(ctx, pool) })
	return httpserver.Serve(ctx, ready, private, voice)
}
