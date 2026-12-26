package main

import (
	"context"
	"example.org/core/internal/students/handlers"
	"net/http"
	"time"
)

func newContextServer(addr string, lookup func(context.Context, string) error) *http.Server {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /students/{id}/context", handlers.API{Lookup: lookup}.GetStudentContext)
	return &http.Server{Addr: addr, Handler: mux, ReadHeaderTimeout: 5 * time.Second}
}
