package app

import (
	"database/sql"
	"errors"
	"net/http"
	"os"
	"time"

	"github.com/riverqueue/river"
	"github.com/riverqueue/river/riverdriver/riverdatabasesql"
	"github.com/riverqueue/river/rivertype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/httpserver"
	studentrepo "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/repository"
	studentservice "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/service"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/handlers"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/queue"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/repository"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/service"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/worker"
)

type Dependencies struct {
	pool     *sql.DB
	tx       *db.TransactionManager
	Students *studentservice.Service
}

func NewDependencies(pool *sql.DB) *Dependencies {
	tx := db.NewTransactionManager(pool)
	students := studentservice.New(studentrepo.NewPostgres(pool), tx)
	return &Dependencies{pool: pool, tx: tx, Students: students}
}

func (d *Dependencies) newPrivateServer() (*http.Server, error) {
	return httpserver.NewPrivate(os.Getenv, func(token string, timeout time.Duration) http.Handler {
		return AgentRoutes(d.Students, token, timeout)
	})
}

func (d *Dependencies) newTelegramPoller() (*handlers.Poller, error) {
	timeout, err := time.ParseDuration(os.Getenv("TELEGRAM_POLL_TIMEOUT"))
	if err != nil {
		return nil, errors.New("invalid TELEGRAM_POLL_TIMEOUT")
	}
	svc, err := d.NewTelegramService(time.Now)
	if err != nil {
		return nil, err
	}
	return handlers.NewPoller(os.Getenv("TELEGRAM_BOT_TOKEN"), timeout, nil, svc.Accept)
}

func (d *Dependencies) telegramRepository() (*repository.Postgres, error) {
	producer, err := river.NewClient(riverdatabasesql.New(d.pool), &river.Config{Schema: "core", PollOnly: true})
	if err != nil {
		return nil, err
	}
	return repository.NewPostgres(d.pool, queue.New(producer)), nil
}

func (d *Dependencies) NewTelegramService(now func() time.Time) (*service.Service, error) {
	repo, err := d.telegramRepository()
	if err != nil {
		return nil, err
	}
	return service.New(repo, d.Students, d.tx, now), nil
}

func (d *Dependencies) NewTelegramWorker(now func() time.Time, middleware ...rivertype.Middleware) (*worker.Runner, error) {
	svc, err := d.NewTelegramService(now)
	if err != nil {
		return nil, err
	}
	return d.newWorker(svc, nil, 0, middleware...)
}

func (d *Dependencies) newWorker(svc *service.Service, dispatcher *service.Dispatcher, timeout time.Duration, middleware ...rivertype.Middleware) (*worker.Runner, error) {
	workers := river.NewWorkers()
	river.AddWorker(workers, worker.NewFreeze(svc))
	queues := map[string]river.QueueConfig{worker.Queue: {MaxWorkers: 4}}
	if dispatcher != nil {
		river.AddWorker(workers, &worker.Dispatch{Service: dispatcher, JobTimeout: timeout})
		queues[worker.AgentQueue] = river.QueueConfig{MaxWorkers: 4}
		queues[worker.DeliveryQueue] = river.QueueConfig{MaxWorkers: 4}
	}
	client, err := river.NewClient(riverdatabasesql.New(d.pool), &river.Config{
		Schema: "core", PollOnly: true, Workers: workers, Middleware: middleware,
		Queues: queues,
	})
	if err != nil {
		return nil, err
	}
	return worker.NewRunner(client, svc, dispatcher), nil
}
