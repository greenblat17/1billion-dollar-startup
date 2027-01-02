package app

import (
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	voice "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/handlers"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/handlers/voiceapi/internalapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/repository"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/service"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/auth"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/handlers"
)

func (d *Dependencies) NewAgentRoutes(token string, timeout time.Duration) (http.Handler, error) {
	producer, err := d.producer()
	if err != nil {
		return nil, err
	}
	handler := handlers.AgentHandler{
		Handler: handlers.New(d.Students, timeout),
		Trials:  service.New(d.Students, repository.NewPostgres(d.pool, producer), d.tx),
	}
	router := chi.NewRouter()
	router.Use(handlers.ResponseHeaders, auth.Bearer(token, handlers.Unauthenticated))
	callbacks := &voice.Voice{Service: &service.Voice{Students: d.Students, Repo: repository.NewPostgres(d.pool, nil), Tx: d.tx}, Timeout: timeout}
	internalapi.HandlerWithOptions(callbacks, internalapi.ChiServerOptions{BaseRouter: router, ErrorHandlerFunc: handlers.InvalidRequest})
	return studentapi.HandlerWithOptions(handler, studentapi.ChiServerOptions{
		BaseRouter:       router,
		ErrorHandlerFunc: handlers.InvalidRequest,
	}), nil
}
