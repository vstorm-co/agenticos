---
name: dev-refresh
description: Reload changes into the local Docker dev stack that already runs this checkout, restarting or rebuilding only what the changes need - "przeładuj zmiany", "odśwież środowisko", "refresh the stack", "pick up my changes", "after a pull / rebase / checkout the console shows old code", "the worker still runs the old code", "I changed backend/.env". Works out what changed (images, compose config and .env, migrations, code the worker does not reload) and does the least that brings the stack up to date. For bringing a stack up or switching between worktrees, it hands over to dev-stack.
---

# Dev refresh: the running stack, brought up to this working tree

This is the dev-stack skill's other half. `dev-stack` starts a checkout's stack or
switches the one running stack between worktrees. This skill keeps a stack that already
runs this checkout up to date with its files, without restarting what did not change.
Both use the same script library (`.claude/skills/dev-stack/scripts/lib.sh`), the same
compose mounts and the same `k-<hash>` image tags, so a refresh starts exactly what
`up.sh` would.

## Do this

From the worktree whose stack is running:

```bash
.claude/skills/dev-refresh/scripts/refresh.sh --dry-run  # what changed, and what it would do
.claude/skills/dev-refresh/scripts/refresh.sh            # do it
.claude/skills/dev-refresh/scripts/refresh.sh --build    # rebuild both images anyway
```

Run `--dry-run` first when the person asked what has to be reloaded, and report its lines.
When they asked to reload, run it directly: it prints the same analysis before it acts.
If this checkout's stack is not running, or another checkout holds the ports, the script
says so and runs dev-stack's `up.sh`, because that is a switch and not a refresh.

## What it compares, and what follows

It keeps no state of its own. Each check compares the working tree with what is running
now, so it gives the right answer after a pull, a rebase, a `git switch` or an edit, and
after a stack someone else started with `up.sh`.

| Check | Changed when | It does | Approximate cost |
|---|---|---|---|
| Backend image | `uv.lock`, `pyproject.toml`, `backend/Dockerfile` or `BACKEND_EXTRAS` differ from the running image's | Reuses a `k-` image with these inputs, or builds one. Then recreates `migrate`, `app` and `worker`. | ~2 min with a build, ~30 s without |
| Frontend image | Any file under `frontend/` except tests | Reuses or builds the image (no hot reload, it is a production build), then recreates `frontend` | ~1.5 min build, ~20 s up |
| Configuration | A service's compose config hash differs from its container's label. This covers the compose files, `compose.mounts.yml` and the values resolved from `backend/.env`. | Recreates that service only | seconds per service |
| Migrations | The database's `alembic_version` is behind this tree's heads (read from the files, without importing the app) | Runs `migrate` once, before anything is recreated | ~20 s |
| Worker code | A file under `backend/app`, `backend/cli` or `emails` is newer than the worker's start | Restarts `worker`, because it does not reload | ~15 s |
| Email templates | A file under `emails` is newer than the API's start | Restarts `app` | ~15 s |
| API code | Python under `backend/app` or `backend/cli` | Nothing: the reload supervisor reloads it. An unhealthy `app` is reported with its log, since a failed reload looks like this. | — |

It recreates with `--no-deps`. Step 0 checked that the dependencies are up, and starting
them again would rerun the one-shot `migrate` for nothing. When nothing differs it says so
and exits without touching the stack. The analysis alone takes about 2 s. Measured here:
a frontend change plus a worker restart took 2 min 18 s, and an email change (restart
`app` and `worker`) took 33 s.

## When it stops instead

- **The database is at a revision this checkout does not have.** This is dev-stack's
  case D, and the script changes nothing. Decide there: reset this worktree's database,
  or downgrade from a checkout that has that revision. Never `alembic stamp` past it.
- **A migration fails.** Nothing else was recreated or restarted yet. Read the
  `migrate` output it printed.
- **A restarted service does not come back healthy.** The script prints its last
  log lines and exits non-zero.

## Things that bite

- **The browser can still show the old frontend.** A recreated `frontend` serves new
  chunks, but an open tab keeps the old ones until it reloads.
- **`make dev` and `make dev-rebuild` bypass this.** They build without the `k-` tags and
  leave out `compose.mounts.yml`. The next refresh sees an image no input hash names. It
  then points the stack back at the `k-` image, or builds one, which is correct but
  costs one rebuild.
- **mtimes, not contents, decide the worker and email checks.** A `touch`, or a checkout
  that rewrote a file to the same content, restarts the worker once. That costs ~15 s.
  The opposite case, a changed file with an older mtime, does not happen with git.
- **Other profiles are not checked.** It looks at `sandbox` and `console`, the profiles
  `up.sh` starts. A `browser` or `objectstore` service you started by hand keeps running
  as it is.
