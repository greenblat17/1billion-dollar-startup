package app

import (
	"errors"
	"net/http"
	"strconv"
	"time"

	"github.com/riverqueue/river/rivertype"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/handlers/agent"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/handlers/botapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/service"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/worker"
)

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
