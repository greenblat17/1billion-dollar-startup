package httpserver

import (
	"context"
	"crypto/tls"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"time"
)

func NewPrivate(env func(string) string, routes func(string, time.Duration) (http.Handler, error)) (*http.Server, error) {
	addr, token := env("CORE_CONTEXT_ADDR"), env("AGENT_TO_CORE_TOKEN")
	cert, key := env("CORE_TLS_CERT_FILE"), env("CORE_TLS_KEY_FILE")
	timeoutValue := env("CORE_CONTEXT_TIMEOUT")
	if addr == "" && token == "" && cert == "" && key == "" && timeoutValue == "" {
		return nil, nil
	}
	timeout, err := time.ParseDuration(timeoutValue)
	if err != nil || timeout <= 0 || timeout > (1<<63-1)/2 {
		return nil, errors.New("invalid CORE_CONTEXT_TIMEOUT")
	}
	if addr == "" || token == "" || strings.ContainsAny(token, " \r\n\t") || cert == "" || key == "" {
		return nil, errors.New("invalid or incomplete Core context configuration")
	}
	handler, err := routes(token, timeout)
	if err != nil {
		return nil, err
	}
	return TLS(addr, cert, key, timeout, handler)
}

func TLS(addr, cert, key string, timeout time.Duration, handler http.Handler) (*http.Server, error) {
	pair, err := tls.LoadX509KeyPair(cert, key)
	if err != nil {
		return nil, errors.New("invalid Core TLS certificate or key")
	}
	return &http.Server{
		Addr:         addr,
		Handler:      handler,
		TLSConfig:    &tls.Config{Certificates: []tls.Certificate{pair}, MinVersion: tls.VersionTLS12},
		ReadTimeout:  timeout,
		WriteTimeout: 2 * timeout,
		IdleTimeout:  timeout,
	}, nil
}

func Serve(ctx context.Context, health http.Handler, listeners ...*http.Server) error {
	server := &http.Server{Addr: ":8080", Handler: health, ReadHeaderTimeout: 5 * time.Second}
	serverResult := make(chan error, 1+len(listeners))
	go func() {
		serverResult <- server.ListenAndServe()
	}()

	for _, listener := range listeners {
		if listener != nil {
			go func() { serverResult <- listener.ListenAndServeTLS("", "") }()
		}
	}
	var serveErr error
	select {
	case err := <-serverResult:
		serveErr = fmt.Errorf("serve Core API: %w", err)
	case <-ctx.Done():
	}
	shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	for _, listener := range listeners {
		if listener != nil {
			serveErr = errors.Join(serveErr, listener.Shutdown(shutdown))
		}
	}
	return errors.Join(serveErr, server.Shutdown(shutdown))
}
