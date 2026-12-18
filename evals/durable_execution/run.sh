#!/usr/bin/env bash
# Start a throwaway Postgres for the experiment, run it, and always remove that container.
set -euo pipefail

NAME="${PROBE_CONTAINER:-agenticos-3585-durable-pg}"
PORT="${PROBE_PORT:-55485}"
IMAGE="${PROBE_IMAGE:-pgvector/pgvector:pg16}"
cd "$(dirname "$0")"

cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM

docker run -d --name "$NAME" -e POSTGRES_PASSWORD=postgres -p "127.0.0.1:${PORT}:5432" "$IMAGE" >/dev/null
until docker exec "$NAME" pg_isready -U postgres >/dev/null 2>&1; do sleep 0.5; done
sleep 1

uv run --frozen python run.py --dsn "postgresql://postgres:postgres@127.0.0.1:${PORT}/postgres" "$@"
