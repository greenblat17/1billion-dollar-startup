package telegram

import (
	"context"
	"database/sql"
	"log/slog"
	"os"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/dto"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
	students "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/repository"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/service"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/handlers"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/repository"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/migrations"
)

type Students struct{}

func (Students) LockForTurn(ctx context.Context, tx *sql.Tx, id entity.StudentID) (bool, error) {
	return students.InTransaction(tx).LockStudentForTurn(ctx, id)
}

func (Students) Resolve(ctx context.Context, tx *sql.Tx, u dto.TelegramUpdate) (entity.StudentID, error) {
	return service.New(students.InTransaction(tx)).ResolveStudent(ctx, u)
}

func Run(ctx context.Context, db *sql.DB, command string) error {
	if err := migrations.CheckReady(ctx, db); err != nil {
		return err
	}
	store, err := repository.New(db, Students{}, time.Now)
	if err != nil {
		return err
	}
	if command == "worker" {
		return store.Run(ctx)
	}
	timeout, _ := time.ParseDuration(os.Getenv("TELEGRAM_POLL_TIMEOUT"))
	poller, err := handlers.NewPoller(os.Getenv("TELEGRAM_BOT_TOKEN"), timeout, nil, store.Accept)
	if err != nil {
		return err
	}
	for ctx.Err() == nil {
		if err = poller.Poll(ctx); err != nil && ctx.Err() == nil {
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
