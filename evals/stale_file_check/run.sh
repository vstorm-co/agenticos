#!/usr/bin/env bash
# Start a throwaway Postgres and sandboxd, migrate, time the check, and always remove what it started.
set -euo pipefail

PREFIX="${PROBE_PREFIX:-agenticos-stale-check}"
DB_PORT="${PROBE_DB_PORT:-55429}"
SANDBOXD_PORT="${PROBE_SANDBOXD_PORT:-18429}"
SANDBOXD_IMAGE="${PROBE_SANDBOXD_IMAGE:-ghcr.io/vstorm-co/sandboxd:0.3.0}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$HERE/../../backend"

if [[ ! "$PREFIX" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]]; then
  echo "PROBE_PREFIX must be a Docker name prefix" >&2
  exit 2
fi

# A new directory per run: the service's sandboxes carry no label, so cleanup finds them by this path.
WORKSPACES="$(mktemp -d "/tmp/${PREFIX}.XXXXXX")"
RUN="${PREFIX}-${WORKSPACES##*.}"
NETWORK=""
DB=""
SANDBOX=""
cleanup() {
  # Never remove a resource by an intended name if creation failed.
  if [ -n "$DB" ]; then docker rm -f "$DB" >/dev/null 2>&1 || true; fi
  if [ -n "$SANDBOX" ]; then
    docker rm -f "$SANDBOX" >/dev/null 2>&1 || true
    docker ps -aq | xargs docker inspect --format '{{.Id}} {{range .HostConfig.Binds}}{{.}} {{end}}' 2>/dev/null \
      | awk -v root="$WORKSPACES/" 'index($0, " " root) { print $1 }' | xargs -r docker rm -f >/dev/null 2>&1 || true
  fi
  if [ -n "$NETWORK" ]; then docker network rm "$NETWORK" >/dev/null 2>&1 || true; fi
  rm -rf "$WORKSPACES" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_ready() {
  local id="$1" deadline=$((SECONDS + 60))
  shift
  until "$@" >/dev/null 2>&1; do
    if (( SECONDS >= deadline )) || [[ "$(docker inspect --format '{{.State.Running}}' "$id")" != true ]]; then
      echo "Container $id did not become ready" >&2
      return 1
    fi
    sleep 0.5
  done
}

TOKEN="$(openssl rand -hex 24)"
chmod 1777 "$WORKSPACES"
# On Docker Desktop the socket belongs to the VM's group 0.
DOCKER_GID=0
if [[ "$(uname -s)" == Linux ]]; then DOCKER_GID="$(stat -Lc '%g' /var/run/docker.sock)"; fi
NETWORK="$(docker network create "${RUN}-net")"

DB="$(docker create --name "${RUN}-db" --network "$NETWORK" \
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=stale_check \
  -p "127.0.0.1:${DB_PORT}:5432" pgvector/pgvector:pg16)"

# A bare workbench runtime: file operations are served from the host directory, never inside it,
# so its packages do not change what is timed.
SANDBOX="$(docker create --name "${RUN}-sandboxd" --network "$NETWORK" --init \
  --group-add "$DOCKER_GID" \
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
  -p "127.0.0.1:${SANDBOXD_PORT}:8080" "$SANDBOXD_IMAGE")"

docker start "$DB" "$SANDBOX" >/dev/null
wait_ready "$DB" docker exec "$DB" pg_isready -U postgres -t 3
wait_ready "$SANDBOX" curl -fsS --max-time 3 "http://127.0.0.1:${SANDBOXD_PORT}/healthz"

export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT="$DB_PORT" POSTGRES_USER=postgres \
  POSTGRES_PASSWORD=postgres POSTGRES_DB=stale_check SANDBOXD_TOKEN="$TOKEN" \
  PROJECT_STALE_FILE_NOTICES=true
cd "$BACKEND"
uv run --frozen alembic upgrade head >/dev/null
uv run --frozen python "$HERE/run.py" --sandboxd-url "http://127.0.0.1:${SANDBOXD_PORT}" "$@"
