package main

import (
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/auth"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/handlers"
)

func agentRoutes(store students.Store, token string, timeout time.Duration) http.Handler {
	router := chi.NewRouter()
	router.Use(handlers.ResponseHeaders, auth.Bearer(token, handlers.Unauthenticated))
	return studentapi.HandlerWithOptions(handlers.API{Store: store, Timeout: timeout}, studentapi.ChiServerOptions{
		BaseRouter:       router,
		ErrorHandlerFunc: handlers.InvalidRequest,
	})
}
