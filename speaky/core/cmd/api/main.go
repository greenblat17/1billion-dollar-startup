package main

import (
	"context"
	"errors"
	"log"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/stdlib"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/health"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/httpserver"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/migrations"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if err := run(ctx, os.Args[1:], os.Getenv("DATABASE_URL")); err != nil {
		log.Fatal(err)
	}
}

func run(ctx context.Context, args []string, databaseURL string) error {
	migrate := len(args) == 1 && args[0] == "migrate"
	if len(args) != 0 && !migrate {
		return errors.New("usage: core [migrate]")
	}

	if !strings.HasPrefix(databaseURL, "postgres://") && !strings.HasPrefix(databaseURL, "postgresql://") {
		return errors.New("DATABASE_URL must be a PostgreSQL connection URL")
	}
	config, err := pgx.ParseConfig(databaseURL)
	if err != nil {
		return errors.New("invalid DATABASE_URL")
	}
	db := stdlib.OpenDB(*config)
	defer func() { _ = db.Close() }()

	if migrate {
		return migrations.Up(ctx, db)
	}

	private, err := httpserver.NewPrivate(os.Getenv, func(token string, timeout time.Duration) http.Handler {
		return agentRoutes(students.Store{DB: db}, token, timeout)
	})
	if err != nil {
		return err
	}
	ready := health.Router(func(ctx context.Context) error { return migrations.CheckReady(ctx, db) })
	return httpserver.Serve(ctx, ready, private)
}
