#!/usr/bin/env bash
# Start a throwaway Postgres and sandboxd, migrate, time the check, and always remove both.
set -euo pipefail

PREFIX="${PROBE_PREFIX:-agenticos-stale-check}"
DB_PORT="${PROBE_DB_PORT:-55429}"
SANDBOXD_PORT="${PROBE_SANDBOXD_PORT:-18429}"
SANDBOXD_IMAGE="${PROBE_SANDBOXD_IMAGE:-ghcr.io/vstorm-co/sandboxd:0.3.0}"
WORKSPACES="${PROBE_WORKSPACES:-/tmp/${PREFIX}-workspaces}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$HERE/../../backend"

NETWORK="${PREFIX}-net"
cleanup() {
  docker rm -f "${PREFIX}-db" "${PREFIX}-sandboxd" >/dev/null 2>&1 || true
  # The sandboxes the service started carry no label; they are the ones bound to this run's directory.
  docker ps -aq | xargs docker inspect --format '{{.Id}} {{range .HostConfig.Binds}}{{.}} {{end}}' 2>/dev/null \
    | awk -v root="$WORKSPACES/" 'index($0, root) { print $1 }' | xargs -r docker rm -f >/dev/null 2>&1 || true
  docker network rm "$NETWORK" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

TOKEN="$(openssl rand -hex 24)"
mkdir -p "$WORKSPACES" && chmod 1777 "$WORKSPACES"
docker network create "$NETWORK" >/dev/null

docker run -d --name "${PREFIX}-db" --network "$NETWORK" \
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=stale_check \
  -p "127.0.0.1:${DB_PORT}:5432" pgvector/pgvector:pg16 >/dev/null

# A bare workbench runtime: file operations are served from the host directory, never inside it,
# so its packages do not change what is timed.
docker run -d --name "${PREFIX}-sandboxd" --network "$NETWORK" --init \
  --group-add 0 \
  -e SANDBOXD_TOKEN="$TOKEN" \
  -e SANDBOXD_HOST=0.0.0.0 -e SANDBOXD_PORT=8080 \
  -e SANDBOXD_WORKSPACE_ROOT="$WORKSPACES" \
  -e SANDBOXD_SANDBOX_UID=10001 \
  -e SANDBOXD_NETWORK_MODE=none \
  -e SANDBOXD_UI_ENABLED=0 \
  -e SANDBOXD_PERSIST_CONTAINERS=false \
  -e SANDBOXD_RUNTIMES='{"workbench":{"description":"Timing only","runtime":{"name":"workbench","base_image":"python:3.12-slim","description":"Timing only"},"mem_limit":"512m","network_mode":"none"}}' \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$WORKSPACES:$WORKSPACES" \
  -p "127.0.0.1:${SANDBOXD_PORT}:8080" "$SANDBOXD_IMAGE" >/dev/null

until docker exec "${PREFIX}-db" pg_isready -U postgres >/dev/null 2>&1; do sleep 0.5; done
until curl -fsS "http://127.0.0.1:${SANDBOXD_PORT}/healthz" >/dev/null 2>&1; do sleep 0.5; done

export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT="$DB_PORT" POSTGRES_USER=postgres \
  POSTGRES_PASSWORD=postgres POSTGRES_DB=stale_check SANDBOXD_TOKEN="$TOKEN" \
  PROJECT_STALE_FILE_NOTICES=true
cd "$BACKEND"
uv run --frozen alembic upgrade head >/dev/null 2>&1
uv run --frozen python "$HERE/run.py" --sandboxd-url "http://127.0.0.1:${SANDBOXD_PORT}" "$@"
