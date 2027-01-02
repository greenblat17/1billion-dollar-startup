package app

import (
	"errors"
	"net/http"
	"net/url"
	"os"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/clients/agent"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/clients/livekit"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/handlers"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/repository"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/service"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/httpserver"
)

func (d *Dependencies) newVoiceServer() (*http.Server, *handlers.Voice, error) {
	addr, cert, key := os.Getenv("CORE_VOICE_ADDR"), os.Getenv("CORE_VOICE_TLS_CERT_FILE"), os.Getenv("CORE_VOICE_TLS_KEY_FILE")
	timeout := os.Getenv("CORE_VOICE_TIMEOUT")
	if addr == "" && cert == "" && key == "" && timeout == "" {
		return nil, nil, nil
	}
	duration, err := time.ParseDuration(timeout)
	if err != nil || duration <= 0 || duration > (1<<63-1)/2 || addr == "" {
		return nil, nil, errors.New("invalid Core voice address or timeout")
	}
	handler, err := d.voiceHandler(os.Getenv, nil, duration)
	if err != nil {
		return nil, nil, err
	}
	server, err := httpserver.TLS(addr, cert, key, duration, handler.Routes())
	return server, handler, err
}

func (d *Dependencies) NewVoiceRoutes(env func(string) string, transport http.RoundTripper, timeout time.Duration) (http.Handler, error) {
	handler, err := d.voiceHandler(env, transport, timeout)
	if err != nil {
		return nil, err
	}
	return handler.Routes(), nil
}
func (d *Dependencies) voiceHandler(env func(string) string, transport http.RoundTripper, timeout time.Duration) (*handlers.Voice, error) {
	bot, public := env("TELEGRAM_BOT_TOKEN"), env("LIVEKIT_PUBLIC_URL")
	u, err := url.Parse(public)
	if err != nil || u.Scheme != "wss" || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || bot == "" || timeout <= 0 {
		return nil, errors.New("invalid public voice configuration")
	}
	client, err := agent.New(env("AGENT_BASE_URL"), env("CORE_TO_AGENT_TOKEN"), transport)
	if err != nil {
		return nil, err
	}
	rooms, err := livekit.New(env("LIVEKIT_URL"), env("LIVEKIT_API_KEY"), env("LIVEKIT_API_SECRET"), env("LIVEKIT_AGENT_NAME"))
	if err != nil {
		return nil, err
	}
	svc := &service.Voice{Tx: d.tx, Students: d.Students, Repo: repository.NewPostgres(d.pool, nil), Agent: client, Rooms: rooms}
	handler := handlers.Voice{Service: svc, BotToken: bot, ServerURL: public, Timeout: timeout}
	return &handler, nil
}
