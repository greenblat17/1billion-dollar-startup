package app

import (
	"context"
	"database/sql"
	"errors"
	"net/http"
	"os"
	"strconv"
	"time"

	"github.com/riverqueue/river"
	"github.com/riverqueue/river/riverdriver/riverdatabasesql"
	"github.com/riverqueue/river/rivertype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/httpserver"
	studentrepo "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/repository"
	studentservice "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/service"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/clients/agent"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/clients/botapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"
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
	return httpserver.NewPrivate(os.Getenv, d.NewAgentRoutes)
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
	accept := svc.Accept
	if raw, restricted := os.LookupEnv("TELEGRAM_ALLOWED_CHAT_ID"); restricted {
		chat, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || chat <= 0 {
			return nil, errors.New("invalid TELEGRAM_ALLOWED_CHAT_ID")
		}
		accept = func(ctx context.Context, u entity.Update) error {
			if u.ChatID != entity.ChatID(chat) {
				// Commit the update ID before advancing the poll offset, without retaining its contents.
				u = entity.Update{BotID: u.BotID, UpdateID: u.UpdateID}
			}
			return svc.Accept(ctx, u)
		}
	}
	return handlers.NewPoller(os.Getenv("TELEGRAM_BOT_TOKEN"), timeout, nil, accept)
}

func (d *Dependencies) producer() (*river.Client[*sql.Tx], error) {
	return river.NewClient(riverdatabasesql.New(d.pool), &river.Config{Schema: "core", PollOnly: true})
}

func (d *Dependencies) telegramRepository() (*repository.Postgres, error) {
	producer, err := d.producer()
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

func (d *Dependencies) NewTextWorker(env func(string) string, agentHTTP, botHTTP http.RoundTripper, middleware ...rivertype.Middleware) (*worker.Runner, error) {
	agentTimeout, err := time.ParseDuration(env("CORE_AGENT_TIMEOUT"))
	if err != nil || agentTimeout <= 0 {
		return nil, errors.New("invalid CORE_AGENT_TIMEOUT")
	}
	sendTimeout, err := time.ParseDuration(env("TELEGRAM_SEND_TIMEOUT"))
	if err != nil || sendTimeout <= 0 || agentTimeout > 1<<63-1-sendTimeout-time.Minute {
		return nil, errors.New("invalid TELEGRAM_SEND_TIMEOUT")
	}
	maxCalls, err := strconv.ParseInt(env("CORE_AGENT_MAX_CALLS"), 10, 32)
	if err != nil || maxCalls < 3 {
		return nil, errors.New("CORE_AGENT_MAX_CALLS must allow submission, lookup and resubmission")
	}
	client, err := agent.New(env("AGENT_BASE_URL"), env("CORE_TO_AGENT_TOKEN"), agentTimeout, agentHTTP)
	if err != nil {
		return nil, err
	}
	bot, err := botapi.NewSender(env("TELEGRAM_BOT_TOKEN"), sendTimeout, botHTTP)
	if err != nil {
		return nil, err
	}
	repo, err := d.telegramRepository()
	if err != nil {
		return nil, err
	}
	dispatcher := service.NewDispatcher(repo, d.Students, d.tx, client, bot, sendTimeout, int32(maxCalls))
	svc := service.New(repo, d.Students, d.tx, time.Now)
	return d.newWorker(svc, dispatcher, agentTimeout+sendTimeout+time.Minute, middleware...)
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
