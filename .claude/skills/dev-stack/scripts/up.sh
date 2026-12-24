#!/usr/bin/env bash
# Start this checkout's dev stack on the default ports (8000, 3000, 5432, 6379),
# stopping whichever other checkout's stack holds them, and building an image
# only when nothing was ever built from the same inputs.
#
#   .claude/skills/dev-stack/scripts/up.sh            # switch to this checkout
#   .claude/skills/dev-stack/scripts/up.sh --build    # rebuild both images anyway
#
# Each image built here also gets a tag naming a hash of its inputs
# (`agenticos_backend:k-<hash>`), so returning to inputs seen before is a
# `docker tag` instead of a build. The backend's inputs are only what the image
# needs once the source is mounted (see compose.mounts.yml): the Dockerfile,
# uv.lock, pyproject.toml and BACKEND_EXTRAS. The frontend has no mounts, so its
# inputs are every file under frontend/ that reaches the build context.
#
# To pick up changes in a stack that is already this checkout's, without
# restarting what did not change, use the dev-refresh skill instead.
set -euo pipefail

FORCE_BUILD=no
[ "${1:-}" = "--build" ] && FORCE_BUILD=yes

# shellcheck source=lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

# 1. Free the ports: stop (never remove) another checkout's stack.
for port in "${DEV_PORTS[@]}"; do
  docker ps --filter "publish=$port" --format '{{.Label "com.docker.compose.project"}}'
done | sort -u | while read -r other; do
  if [ -n "$other" ] && [ "$other" != "$PROJECT" ]; then
    echo "▶ Stopping $other - it holds the dev ports (its containers and data are kept)"
    docker compose -p "$other" stop
  fi
done

# 2. Images: reuse one built from the same inputs, or build and remember it.
ensure_image app agenticos_backend "$backend_key"
ensure_image frontend agenticos_frontend "$frontend_key"

# 3. Start. Migrations run as the `migrate` service from this checkout's files.
make -s sandbox-token sandbox-workspace >/dev/null
fresh=no
docker volume inspect "${PROJECT}_postgres_data" >/dev/null 2>&1 || fresh=yes

if ! "${COMPOSE[@]}" "${PROFILES[@]}" up -d --wait; then
  echo ""
  echo "✗ The stack did not come up. The migration log, if it got that far:"
  "${COMPOSE[@]}" logs --no-log-prefix --tail 15 migrate || true
  echo "  'Can't locate revision' means this database holds a migration this checkout"
  echo "  does not have - see the dev-stack skill, case D."
  exit 1
fi

if [ "$fresh" = yes ]; then
  echo "▶ New database - creating the organization and owner"
  "${COMPOSE[@]}" exec -T app agenticos cmd bootstrap | tail -3
fi

revision=$(db_revision)
echo ""
echo "🚀 $PROJECT is up - console http://localhost:3000, API http://localhost:8000"
echo "   database at: $revision"
echo "   sign in as admin@example.com / admin123 (unless you changed it)"
