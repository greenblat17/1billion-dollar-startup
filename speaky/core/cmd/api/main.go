package main

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/stdlib"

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

	contextServer, err := newContextServer(db, os.Getenv)
	if err != nil {
		return err
	}
	server := &http.Server{
		Addr: ":8080",
		Handler: healthRouter(func(ctx context.Context) error {
			return migrations.CheckReady(ctx, db)
		}),
		ReadHeaderTimeout: 5 * time.Second,
	}
	serverResult := make(chan error, 2)
	go func() {
		serverResult <- server.ListenAndServe()
	}()

	if contextServer != nil {
		go func() { serverResult <- contextServer.ListenAndServeTLS("", "") }()
	}
	var serveErr error
	select {
	case err := <-serverResult:
		serveErr = fmt.Errorf("serve Core API: %w", err)
	case <-ctx.Done():
	}
	shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if contextServer != nil {
		serveErr = errors.Join(serveErr, contextServer.Shutdown(shutdown))
	}
	return errors.Join(serveErr, server.Shutdown(shutdown))
}
