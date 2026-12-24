# Shared by up.sh and the dev-refresh skill's refresh.sh. Source it; it changes to
# the repository root and defines:
#
#   ROOT, COMPOSE (the compose command with this skill's mounts), PROFILES,
#   PROJECT (this checkout's compose project), DEV_PORTS,
#   backend_key / frontend_key (hashes of each image's inputs),
#   hash_files, image_for_key, ensure_image, db_revision.
#
# Both scripts must agree on these: the image an input hash names (`k-<hash>`) is
# how refresh.sh knows whether the running image is the one up.sh would start.

DEV_STACK_SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT=$(git rev-parse --show-toplevel)
cd "$ROOT"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.override.yml -f "$DEV_STACK_SCRIPTS/compose.mounts.yml")
PROFILES=(--profile sandbox --profile console)
DEV_PORTS=(8000 3000 5432 6379)

# What the Makefile exports for the sandbox service's socket group.
if [ "$(uname -s)" = Linux ]; then
  export DOCKER_GID="${DOCKER_GID:-$(stat -Lc '%g' /var/run/docker.sock)}"
else
  export DOCKER_GID="${DOCKER_GID:-0}"
fi

PROJECT=$("${COMPOSE[@]}" config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')

hash_files() {
  # Tracked and untracked-but-not-ignored files, as the working tree has them now.
  git ls-files -co --exclude-standard -- "$@" \
    | sort -u \
    | while IFS= read -r file; do [ -f "$file" ] && printf '%s\0' "$file"; done \
    | xargs -0 sha256sum \
    | sha256sum | cut -c1-16
}

# The backend image carries only dependencies (the source is mounted); the
# frontend has no mounts, so every file reaching its build context counts.
# Test files are in frontend/.dockerignore, so they never change the image.
backend_key=$( { hash_files backend/Dockerfile backend/uv.lock backend/pyproject.toml; echo "${BACKEND_EXTRAS:-}"; } | sha256sum | cut -c1-16)
frontend_key=$(hash_files frontend ':(exclude,glob)frontend/**/*.test.ts' ':(exclude,glob)frontend/**/*.test.tsx')

# The id of the image built from these inputs, or nothing when none was.
image_for_key() {
  docker image inspect -f '{{.Id}}' "$1:k-$2" 2>/dev/null || true
}

# Point `<image>:dev` at the image built from these inputs, building it only when
# none was. FORCE_BUILD=yes builds regardless.
ensure_image() {
  local service=$1 image=$2 key=$3
  local cached="$image:k-$key"
  if [ "${FORCE_BUILD:-no}" = no ] && docker image inspect "$cached" >/dev/null 2>&1; then
    if [ "$(docker image inspect -f '{{.Id}}' "$image:dev" 2>/dev/null)" = "$(docker image inspect -f '{{.Id}}' "$cached")" ]; then
      echo "✓ $image:dev already built from these inputs"
    else
      docker tag "$cached" "$image:dev"
      echo "✓ $image:dev reused from $cached - no build"
    fi
  else
    echo "▶ Building $image:dev (no image from these inputs yet)"
    "${COMPOSE[@]}" --profile console build "$service"
    docker tag "$image:dev" "$cached"
  fi
}

# Straight from the table: `agenticos db current` imports the whole app (~20s).
db_revision() {
  "${COMPOSE[@]}" exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"'
}
