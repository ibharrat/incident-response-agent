# Multi-stage build: compile in a big image, run in a tiny one.

# ---- Stage 1: build. Has the full Go toolchain (~300 MB), used only to compile.
FROM golang:1.27-alpine AS build
WORKDIR /src

# Download dependencies first so this layer is cached when only code changes.
COPY go.mod go.sum ./
RUN go mod download

COPY *.go ./
# CGO_ENABLED=0 -> a fully static binary that needs no system libraries.
# -s -w strips debug info to make it smaller.
RUN CGO_ENABLED=0 go build -ldflags="-s -w" -o /inventory-svc .

# ---- Stage 2: run. "distroless" = no shell, no package manager, almost nothing
# an attacker could use. Runs as a non-root user by default (:nonroot).
FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /inventory-svc /inventory-svc
EXPOSE 8080
ENTRYPOINT ["/inventory-svc"]
