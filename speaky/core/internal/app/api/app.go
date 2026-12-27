package api

import (
	"context"
	"errors"
	"net/http"
	"os"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/health"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/httpserver"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/repository"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/service"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/migrations"
)

func Run(ctx context.Context, args []string) error {
	databaseURL := os.Getenv("DATABASE_URL")
	migrate := len(args) == 1 && args[0] == "migrate"
	if len(args) != 0 && !migrate {
		return errors.New("usage: core [migrate]")
	}

	pool, err := db.Open(databaseURL)
	if err != nil {
		return err
	}
	defer func() { _ = pool.Close() }()

	if migrate {
		return migrations.Up(ctx, pool)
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
