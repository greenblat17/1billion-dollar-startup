package app

import (
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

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
	return studentapi.HandlerWithOptions(handler, studentapi.ChiServerOptions{
		BaseRouter:       router,
		ErrorHandlerFunc: handlers.InvalidRequest,
	}), nil
}
