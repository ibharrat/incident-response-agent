package main

// Prometheus metrics for inventory-svc: same names, labels and buckets as
// orders-api (see its metrics.py), so one query works for both services.

import (
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
)

// promauto creates each metric and registers it, so /metrics includes it.
var (
	requests = promauto.NewCounterVec(prometheus.CounterOpts{
		Name: "http_requests_total",
		Help: "Finished HTTP requests",
	}, []string{"method", "path", "status"})

	duration = promauto.NewHistogramVec(prometheus.HistogramOpts{
		Name:    "http_request_duration_seconds",
		Help:    "Time taken to handle a request",
		Buckets: []float64{0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 1.5, 2, 2.5, 5},
	}, []string{"method", "path"})
)

// recordRequest adds one finished request to the totals.
func recordRequest(r *http.Request, status int, took time.Duration) {
	// r.Pattern is the route that matched, such as "GET /stock/{sku}". Keep only the
	// path part. We never use the real URL: every sku would become its own metric.
	_, path, found := strings.Cut(r.Pattern, " ")
	if !found {
		path = "unmatched"
	}
	requests.WithLabelValues(r.Method, path, strconv.Itoa(status)).Inc()
	duration.WithLabelValues(r.Method, path).Observe(took.Seconds())
}
