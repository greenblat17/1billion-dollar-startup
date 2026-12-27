package main

import (
	"context"
	"log"
	"os"
	"os/signal"
	"syscall"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/app/api"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if err := api.Run(ctx, os.Args[1:]); err != nil {
		log.Fatal(err)
	}
}
