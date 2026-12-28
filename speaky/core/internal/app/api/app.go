package api

import (
	"context"
	"errors"
	"net/http"
	"os"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app/telegram"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/health"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/httpserver"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/repository"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/service"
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

	if len(args) == 1 {
		switch args[0] {
		case "migrate":
			return migrations.Up(ctx, pool)
		case "poll", "worker":
			return telegram.Run(ctx, pool, args[0])
		default:
			return errors.New("usage: core [migrate|poll|worker]")
		}
	}

	students := service.New(repository.NewPostgres(pool))
	private, err := httpserver.NewPrivate(os.Getenv, func(token string, timeout time.Duration) http.Handler {
		return AgentRoutes(students, token, timeout)
	})
	if err != nil {
		return err
	}
	ready := health.Router(func(ctx context.Context) error { return migrations.CheckReady(ctx, pool) })
	return httpserver.Serve(ctx, ready, private)
}
