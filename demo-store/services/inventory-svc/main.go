// inventory-svc: owns the stock counts for the demo store.
//
// Endpoints (orders-api depends on this contract):
//
//	GET  /stock/{sku}             current stock               200 / 404
//	POST /reserve {sku, qty}      take stock for an order     200 / 409 out of stock / 404 / 400
//	POST /release {sku, qty}      give reserved stock back    200 / 404 / 400
//	GET  /health                  can we reach the database?  200 / 503
package main

import (
	"context"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"os"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// server holds what every handler needs: here, just the database pool.
type server struct {
	db *pgxpool.Pool
}

// stockChange is the JSON body of /reserve and /release.
// The `json:"sku"` tags map JSON field names to Go fields.
type stockChange struct {
	SKU string `json:"sku"`
	Qty int    `json:"qty"`
}

func main() {
	// Docker runs "inventory-svc healthcheck" to check the running server (see compose.yml).
	if len(os.Args) > 1 && os.Args[1] == "healthcheck" {
		os.Exit(healthcheck())
	}

	dbURL := os.Getenv("DATABASE_URL")
	if dbURL == "" {
		log.Fatal("DATABASE_URL is required") // fail fast at startup, like orders-api
	}

	// A connection pool, same idea as orders-api's ConnectionPool.
	pool, err := pgxpool.New(context.Background(), dbURL)
	if err != nil {
		log.Fatalf("create database pool: %v", err)
	}
	defer pool.Close() // runs when main() returns

	s := &server{db: pool}

	// Routing: "METHOD /path" -> handler function. {sku} is a path variable.
	mux := http.NewServeMux()
	mux.HandleFunc("GET /stock/{sku}", s.getStock)
	mux.HandleFunc("POST /reserve", s.reserve)
	mux.HandleFunc("POST /release", s.release)
	mux.HandleFunc("GET /health", s.health)

	srv := &http.Server{
		Addr:              ":8080",
		Handler:           mux,
		ReadHeaderTimeout: 5 * time.Second, // don't let slow clients hold connections forever
	}
	log.Printf("inventory-svc listening on %s", srv.Addr)
	log.Fatal(srv.ListenAndServe()) // blocks forever unless the server fails
}

// ------------------------------------------------------------------ handlers

func (s *server) getStock(w http.ResponseWriter, r *http.Request) {
	sku := r.PathValue("sku")

	var stock int
	err := s.db.QueryRow(r.Context(),
		"SELECT stock FROM products WHERE sku = $1", sku, // $1 = safe placeholder (like %s in psycopg)
	).Scan(&stock) // copy the result column into the stock variable

	if errors.Is(err, pgx.ErrNoRows) {
		writeError(w, http.StatusNotFound, "unknown product "+sku)
		return
	}
	if err != nil {
		log.Printf("getStock %s: %v", sku, err)
		writeError(w, http.StatusInternalServerError, "database error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"sku": sku, "stock": stock})
}

// reserve takes stock for an order (orders-api depends on these status codes):
//
//	200  {"sku": ..., "reserved": qty}   enough stock: it has been reduced
//	409  sold out                         product exists, not enough stock
//	404  unknown product                  no such sku
//	400  bad request                      invalid body (decodeStockChange)
//	500  database error                   any unexpected database failure
//
// The stock check and the decrement are one atomic UPDATE (WHERE stock >= qty),
// so two orders arriving at once can never oversell. If no row changed, a
// second lookup tells "unknown sku" (404) apart from "not enough stock" (409).
func (s *server) reserve(w http.ResponseWriter, r *http.Request) {
	req, ok := decodeStockChange(w, r)
	if !ok {
		return // decodeStockChange already sent a 400
	}

	tag, err := s.db.Exec(r.Context(),
		"UPDATE products SET stock = stock - $1 WHERE sku = $2 AND stock >= $1", req.Qty, req.SKU)
	if err != nil {
		log.Printf("reserve %s x%d: %v", req.SKU, req.Qty, err)
		writeError(w, http.StatusInternalServerError, "database error")
		return
	}
	if tag.RowsAffected() == 0 {
		itemExist, err2 := s.db.Exec(r.Context(),
			"SELECT stock FROM products WHERE sku = $1", req.SKU)
		if err2 != nil {
			log.Printf("lookup %s x%d: %v", req.SKU, req.Qty, err2)
			writeError(w, http.StatusInternalServerError, "database error")
			return
		}
		if itemExist.RowsAffected() == 0 {
			writeError(w, http.StatusNotFound, "unknown product "+req.SKU)
			return
		} else {
			writeError(w, http.StatusConflict, "sold out "+req.SKU)
			return
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"sku": req.SKU, "reserved": req.Qty})
}

// release gives stock back (orders-api calls it to undo a reserve).
func (s *server) release(w http.ResponseWriter, r *http.Request) {
	req, ok := decodeStockChange(w, r)
	if !ok {
		return // decodeStockChange already sent a 400
	}

	tag, err := s.db.Exec(r.Context(),
		"UPDATE products SET stock = stock + $1 WHERE sku = $2", req.Qty, req.SKU)
	if err != nil {
		log.Printf("release %s x%d: %v", req.SKU, req.Qty, err)
		writeError(w, http.StatusInternalServerError, "database error")
		return
	}
	if tag.RowsAffected() == 0 {
		writeError(w, http.StatusNotFound, "unknown product "+req.SKU)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"sku": req.SKU, "released": req.Qty})
}

func (s *server) health(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
	defer cancel()
	if err := s.db.Ping(ctx); err != nil {
		writeError(w, http.StatusServiceUnavailable, "database unreachable")
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

// ------------------------------------------------------------------ helpers

// decodeStockChange reads and validates a {sku, qty} body.
// It returns ok=false (after sending a 400) if the body is bad.
func decodeStockChange(w http.ResponseWriter, r *http.Request) (stockChange, bool) {
	var req stockChange
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid JSON body")
		return req, false
	}
	if req.SKU == "" || req.Qty <= 0 {
		writeError(w, http.StatusBadRequest, "sku is required and qty must be > 0")
		return req, false
	}
	return req, true
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(body)
}

// writeError uses {"detail": ...}, the same error shape as FastAPI in orders-api.
func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"detail": msg})
}

// healthcheck calls our own /health. The runtime image has no curl or shell,
// so the binary checks itself. Returns the process exit code: 0 healthy, 1 not.
func healthcheck() int {
	client := http.Client{Timeout: 2 * time.Second}
	resp, err := client.Get("http://localhost:8080/health")
	if err != nil || resp.StatusCode != http.StatusOK {
		return 1
	}
	return 0
}
