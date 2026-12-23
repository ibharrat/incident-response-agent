package main

// Structured logging: every log line is one JSON object, with the same field
// names as orders-api (see its jsonlog.py):
//
//	time, level, service, msg, request_id   + request lines: method, path, status, duration_ms
//	                                        + failures:      error

import (
	"context"
	"crypto/rand"
	"log/slog"
	"net/http"
	"os"
	"time"
)

// setupLogging makes slog (Go's built-in structured logger) write JSON to stdout.
func setupLogging() {
	handler := slog.NewJSONHandler(os.Stdout, nil)
	slog.SetDefault(slog.New(handler).With("service", "inventory-svc"))
}

// ctxKey is a private type, so no other package can clash with our context key.
type ctxKey struct{}

// logger returns a logger that adds the current request's ID to every line.
func logger(ctx context.Context) *slog.Logger {
	if id, ok := ctx.Value(ctxKey{}).(string); ok {
		return slog.With("request_id", id)
	}
	return slog.Default()
}

// statusRecorder wraps a ResponseWriter to remember the status code,
// because Go gives no way to read it back after WriteHeader.
type statusRecorder struct {
	http.ResponseWriter // embedded: we inherit all its methods...
	status              int
}

// ...and override just this one.
func (r *statusRecorder) WriteHeader(status int) {
	r.status = status
	r.ResponseWriter.WriteHeader(status)
}

// logRequests is middleware: it wraps every handler then logs and counts each request.
func logRequests(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Reuse the caller's ID so both services' lines match. Make one if it's missing.
		id := r.Header.Get("X-Request-ID")
		if id == "" {
			id = rand.Text()
		}
		w.Header().Set("X-Request-ID", id)
		ctx := context.WithValue(r.Context(), ctxKey{}, id)

		rec := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
		start := time.Now()
		r = r.WithContext(ctx)
		next.ServeHTTP(rec, r)
		took := time.Since(start)

		// Health checks and metrics repeat every few seconds: log them only when they fail.
		quiet := r.URL.Path == "/health" || r.URL.Path == "/metrics"
		if !quiet {
			recordRequest(r, rec.status, took)
		}
		if quiet && rec.status < 400 {
			return
		}
		level := slog.LevelInfo
		if rec.status >= 500 {
			level = slog.LevelError
		} else if rec.status >= 400 {
			level = slog.LevelWarn
		}
		logger(ctx).Log(ctx, level, "request",
			"method", r.Method,
			"path", r.URL.Path,
			"status", rec.status,
			"duration_ms", float64(took.Microseconds())/1000,
		)
	})
}
