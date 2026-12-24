#!/usr/bin/env bash
# Bring the running dev stack of this checkout up to date with its working tree,
# touching only what changed. Shares dev-stack's lib.sh, mounts and image tags,
# so what it starts is exactly what dev-stack's up.sh would start.
#
#   .claude/skills/dev-refresh/scripts/refresh.sh            # refresh
#   .claude/skills/dev-refresh/scripts/refresh.sh --dry-run  # only say what it would do
#   .claude/skills/dev-refresh/scripts/refresh.sh --build    # rebuild both images anyway
#
# It keeps no state of its own: every decision compares the working tree with
# what is running now.
#
#   images      the running container's image against the `k-<hash>` image of
#               this tree's inputs - a rebuild only where no image has them
#   config      compose's config hash per service against the container's label;
#               it covers the compose files and the resolved backend/.env
#   migrations  the database's alembic_version against the heads of this tree's
#               backend/alembic/versions - no app import, no container
#   code        files under the worker's mounts newer than the worker's start;
#               the API reloads its own Python, so only emails restart it
#
# A stack that is not this checkout's, or not up, is dev-stack's job: the script
# hands over to up.sh.
set -euo pipefail

DRY=no
FORCE_BUILD=no
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=yes ;;
    --build) FORCE_BUILD=yes ;;
    -h | --help) sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

SKILLS="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=../../dev-stack/scripts/lib.sh
source "$SKILLS/dev-stack/scripts/lib.sh"
UP="$SKILLS/dev-stack/scripts/up.sh"

container() {
  docker ps -aq --filter "label=com.docker.compose.project=$PROJECT" \
    --filter "label=com.docker.compose.service=$1" | head -1
}
is_running() { [ -n "$1" ] && [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]; }
started_at() { date -d "$(docker inspect -f '{{.State.StartedAt}}' "$1")" '+%Y-%m-%d %H:%M:%S.%N'; }
# The first file under these paths changed after the container started, if any.
newer_than_start() {
  local since=$1; shift
  find "$@" -type f -newermt "$since" -not -path '*/__pycache__/*' -print -quit 2>/dev/null || true
}
contains() { local needle=$1; shift; for item in "$@"; do [ "$item" = "$needle" ] && return 0; done; return 1; }

# 0. Only a stack that is this checkout's and up can be refreshed.
holders=$(for port in "${DEV_PORTS[@]}"; do
  docker ps --filter "publish=$port" --format '{{.Label "com.docker.compose.project"}}'
done | sort -u | grep -vx "$PROJECT" | grep -v '^$' || true)
app=$(container app)
db=$(container db)
if [ -n "$holders" ] || ! is_running "$app" || ! is_running "$db"; then
  if [ -n "$holders" ]; then
    reason="the dev ports are held by $(echo "$holders" | paste -sd, -)"
  else
    reason="$PROJECT is not running"
  fi
  echo "▶ Nothing to refresh in place: $reason - this is a switch, dev-stack's up.sh does it"
  [ "$DRY" = yes ] && exit 0
  [ "$FORCE_BUILD" = yes ] && exec "$UP" --build
  exec "$UP"
fi

echo "▶ Comparing $PROJECT with this working tree"
build=()     # images to point at this tree's inputs: backend, frontend
recreate=()  # services compose has to recreate
restart=()   # services whose process has to start again on the same container
migrate=no

# 1. Images.
want=$(image_for_key agenticos_backend "$backend_key")
have=$(docker inspect -f '{{.Image}}' "$app")
if [ "$FORCE_BUILD" = yes ] || [ "$want" != "$have" ]; then
  build+=(backend)
  recreate+=(migrate app worker)
  if [ -z "$want" ]; then
    echo "  backend image   dependencies changed (uv.lock, pyproject.toml, Dockerfile or BACKEND_EXTRAS) - build"
  else
    echo "  backend image   an image from these inputs exists (k-$backend_key) - reuse, no build"
  fi
fi
frontend=$(container frontend)
want=$(image_for_key agenticos_frontend "$frontend_key")
have=$([ -n "$frontend" ] && docker inspect -f '{{.Image}}' "$frontend" || true)
if [ "$FORCE_BUILD" = yes ] || [ "$want" != "$have" ]; then
  build+=(frontend)
  recreate+=(frontend)
  if [ -z "$want" ]; then
    echo "  frontend image  files under frontend/ changed - production build (~1.5 min)"
  else
    echo "  frontend image  an image from these inputs exists (k-$frontend_key) - reuse, no build"
  fi
fi

# 2. Configuration: compose files, mounts and the resolved backend/.env.
while read -r service hash; do
  [ -z "$service" ] && continue
  id=$(container "$service")
  if [ -z "$id" ]; then
    contains "$service" "${recreate[@]}" || recreate+=("$service")
    echo "  $service  has no container yet - create"
  elif [ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.config-hash"}}' "$id")" != "$hash" ]; then
    contains "$service" "${recreate[@]}" || recreate+=("$service")
    echo "  $service  configuration or environment changed - recreate"
  fi
done < <("${COMPOSE[@]}" "${PROFILES[@]}" config --hash '*')

# 3. Migrations, read from the files: importing the app to ask alembic takes ~20s.
revision=$(db_revision)
state=$(python3 - "$revision" <<'PY'
import glob, re, sys

revisions, parents = set(), set()
for path in glob.glob("backend/alembic/versions/*.py"):
    text = open(path, encoding="utf-8").read()
    rev = re.search(r"^revision\b[^=]*=\s*['\"]([^'\"]+)", text, re.M)
    down = re.search(r"^down_revision\b[^=]*=\s*(\([^)]*\)|.+)$", text, re.M)
    if rev:
        revisions.add(rev.group(1))
    if down:
        parents.update(re.findall(r"['\"]([^'\"]+)['\"]", down.group(1)))
current = sys.argv[1].strip()
heads = revisions - parents
print("head" if current in heads else "behind" if current in revisions else "unknown")
PY
)
case "$state" in
  head) ;;
  behind)
    migrate=yes
    echo "  database        at $revision, behind this tree's migrations - upgrade"
    ;;
  *)
    echo ""
    echo "✗ The database is at '${revision:-nothing}', a revision this checkout does not have."
    echo "  Nothing was changed. This is dev-stack's case D: reset this worktree's database,"
    echo "  or downgrade from a checkout that has that revision - see the dev-stack skill."
    exit 1
    ;;
esac

# 4. Code a running process does not reload by itself.
worker=$(container worker)
if is_running "$worker" && ! contains worker "${recreate[@]}"; then
  changed=$(newer_than_start "$(started_at "$worker")" backend/app backend/cli emails)
  if [ -n "$changed" ]; then
    restart+=(worker)
    echo "  worker          code changed since it started (${changed#./}) - restart"
  fi
fi
if ! contains app "${recreate[@]}"; then
  changed=$(newer_than_start "$(started_at "$app")" emails)
  if [ -n "$changed" ]; then
    restart+=(app)
    echo "  app             email templates changed since it started - restart"
  fi
  # Its Python it reloads by itself; a reload that failed shows as unhealthy.
  if [ "$(docker inspect -f '{{.State.Health.Status}}' "$app")" != healthy ]; then
    echo "  app             not healthy - a reload that failed does this; its log:"
    "${COMPOSE[@]}" logs --no-log-prefix --tail 15 app | sed 's/^/                  /' || true
  fi
fi

if [ ${#build[@]} -eq 0 ] && [ ${#recreate[@]} -eq 0 ] && [ ${#restart[@]} -eq 0 ] && [ "$migrate" = no ]; then
  echo "✓ $PROJECT already runs this working tree - nothing to refresh"
  exit 0
fi
if [ "$DRY" = yes ]; then
  echo "(dry run - nothing changed)"
  exit 0
fi

# Execute, cheapest consequence last.
contains backend "${build[@]}" && ensure_image app agenticos_backend "$backend_key"
contains frontend "${build[@]}" && ensure_image frontend agenticos_frontend "$frontend_key"

# Before anything is recreated, so a new container meets the schema it expects. A
# recreated `migrate` runs them itself, ahead of the app and worker that wait on it.
if [ "$migrate" = yes ] && ! contains migrate "${recreate[@]}"; then
  echo "▶ Applying migrations"
  if ! "${COMPOSE[@]}" run --rm --no-deps migrate; then
    echo "✗ The migration failed - nothing else was touched"
    exit 1
  fi
fi

if [ ${#recreate[@]} -gt 0 ]; then
  echo "▶ Recreating ${recreate[*]}"
  make -s sandbox-token sandbox-workspace >/dev/null
  # --no-deps: what they depend on is already up (step 0 checked), and starting it
  # again would rerun the one-shot migrate for nothing.
  if ! "${COMPOSE[@]}" "${PROFILES[@]}" up -d --wait --no-build --no-deps "${recreate[@]}"; then
    echo "✗ Did not come up. The migration log, if it got that far:"
    "${COMPOSE[@]}" logs --no-log-prefix --tail 15 migrate || true
    exit 1
  fi
fi

if [ ${#restart[@]} -gt 0 ]; then
  echo "▶ Restarting ${restart[*]}"
  "${COMPOSE[@]}" restart "${restart[@]}"
  for service in "${restart[@]}"; do
    id=$(container "$service")
    for _ in $(seq 90); do
      status=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id")
      [ "$status" = healthy ] || [ "$status" = running ] && break
      sleep 2
    done
    if [ "$status" != healthy ] && [ "$status" != running ]; then
      echo "✗ $service is $status after the restart:"
      "${COMPOSE[@]}" logs --no-log-prefix --tail 20 "$service" || true
      exit 1
    fi
  done
fi

echo ""
echo "🔄 $PROJECT refreshed - console http://localhost:3000, API http://localhost:8000"
echo "   database at: $(db_revision)"
