---
name: dev-stack
description: Bring up, switch or reset the local Docker dev stack for one checkout or git worktree on the default ports (8000, 3000, 5432, 6379) - "postaw środowisko", "run this branch locally", "switch the stack to this worktree", "check this feature in the browser". Also for "port is already allocated", "Can't locate revision" from the migrate container, an API that never starts after switching branches, a console still showing another branch's frontend, and deciding when an image or the database has to be rebuilt.
---

# Dev stack — one checkout at a time, on the default ports

First setup of a clone (`backend/.env`, the images, bootstrap) is `docs/install.md`
("Or build it from a clone"). This skill is what that page does not cover: moving the
one running stack between worktrees as fast as possible, and what to do about the
database when the schema differs between them.

## Do this

From the worktree you want to run:

```bash
.claude/skills/dev-stack/scripts/up.sh          # switch to this checkout
.claude/skills/dev-stack/scripts/up.sh --build  # rebuild both images regardless
```

It stops (never removes) whichever other checkout's stack holds the ports, reuses
or builds the two images, starts the stack with this checkout's migrations, and
creates the owner (`admin@example.com` / `admin123`) when the database is new.
The browser keeps the other stack's session cookie, so sign in again after a switch.

## Why a switch rarely builds

The compose project is named after the worktree directory, so **every worktree has
its own database volume**. Images are not per worktree: `agenticos_backend:dev` and
`agenticos_frontend:dev` are one tag each, shared by every checkout.

`scripts/compose.mounts.yml` mounts the backend source into `migrate` and `worker`,
as the override already does for `app`. The backend image then carries only the
dependencies, and `migrate` runs the migrations of the checkout you are in, never the
ones baked into whichever checkout built the image last.

Every image `up.sh` builds also gets a tag named after a hash of its inputs
(`agenticos_backend:k-<hash>`). Inputs seen before are a `docker tag`, not a build.

| What differs from the last image built | What happens | Cost measured here |
|---|---|---|
| Nothing, or only Python under `backend/app` or `backend/cli`, migrations, emails | Reused: source is mounted | under 1 s, then ~25 s for `up` (the migrate run) |
| `backend/uv.lock`, `pyproject.toml`, `Dockerfile` or `BACKEND_EXTRAS` | Backend build, unless a `k-` tag has these inputs | ~2 min, most of it exporting the image |
| Any file under `frontend/` except `*.test.ts(x)` | Frontend build, unless a `k-` tag has these inputs | ~1.5 min (`bun run build`) |
| Database | Never built: it is the `pgvector/pgvector:pg16` image | — |

While the stack runs, picking up changes is the **dev-refresh** skill
(`.claude/skills/dev-refresh/scripts/refresh.sh`). It compares the running stack
with the working tree and does only what the changes need: a rebuild or `k-` reuse of
the image whose inputs changed, a recreate of a service whose config or `backend/.env`
changed, the new migrations, and a restart of the worker. An edit under `backend/app`
reloads the API by itself. For a frontend you are iterating on, `bun dev` on the host
against this API is faster than rebuilding the image, if bun is installed.

`up.sh` and `refresh.sh` share `scripts/lib.sh`: the compose command, the project name
and the input hashes behind the `k-` tags. Change these there, never in one script
alone, or a refresh stops recognising the images `up.sh` starts.

## The database, case by case

Each case is the worktree you are switching to. "Its migrations" means the files in
that worktree's `backend/alembic/versions/`.

**A. Its database exists and its migrations only add to it** (same branch, or a pull
that brought new migrations). `up.sh`. The migrate service applies what is new.
Nothing to rebuild.

**B. Switching between worktrees whose schemas differ.** `up.sh` in the other worktree.
Each has its own database at its own revision, so a schema difference between
features costs nothing. This is why one feature per worktree is the arrangement to keep.

**C. New worktree, no database yet.** `up.sh`. Migrations run from an empty database
and the owner is created. A minute, and no data.

**C'. New worktree that should start with another worktree's data.** Copy the volume
before the first `up.sh`, with the source database stopped so the copy is consistent:

```bash
SRC=<source project, the other worktree's directory name>
DST=$(basename "$PWD")                     # this worktree's project
docker compose -p "$SRC" stop db
docker compose -f docker-compose.yml -f docker-compose.override.yml create db   # labelled volume
docker run --rm -v "${SRC}_postgres_data:/from:ro" -v "${DST}_postgres_data:/to" \
  alpine sh -c 'cp -a /from/. /to/'
.claude/skills/dev-stack/scripts/up.sh
```

This works only if the source's revision is among this worktree's migrations
(`docker compose -p "$SRC" start db` and read `select version_num from alembic_version`,
then look for that file here). If it is not, it is case D on the first start.

**D. The database holds a migration this worktree does not have.** The migrate
container fails with `Can't locate revision '<id>'` and `app` never starts. It happens
after switching branches inside one worktree, after a rebase that renumbered a
migration, or after copying data from a branch ahead of this one (C'). Choose by
whether the data matters:

- It does not (the usual case): reset this worktree's database and start again.
  ```bash
  docker compose -p "$(basename "$PWD")" down -v   # deletes this worktree's data only
  .claude/skills/dev-stack/scripts/up.sh
  ```
- It does: in this worktree, check out a commit that has `<id>`, bring the stack up,
  downgrade to a revision both commits have, and go back. The migrations are read from
  this worktree's files, so the downgrade has to run while they include `<id>`.
  ```bash
  git switch <branch with id>        # or the commit before the rebase
  .claude/skills/dev-stack/scripts/up.sh
  docker compose exec app agenticos db downgrade <revision both have>
  git switch -                       # then up.sh again
  ```
  Data copied from a branch ahead of this one (C') is easier to fix at the source:
  downgrade there before copying.
  Never `alembic stamp` past a revision whose schema change was not applied: the
  database then claims a schema it does not have, and the failure turns up later,
  somewhere else.

**E. Two branches in one directory.** They share one database. Going forward is case A,
going back is case D. Prefer a worktree per feature (`git worktree add`), which turns
both into case B.

## Things that bite

- **`make dev` still works, but differently.** It always builds both images and leaves
  out `compose.mounts.yml`, so `migrate` runs the migrations baked into the image.
  After `make dev` in another worktree, `docker compose up` here would run that
  worktree's migrations on this database. `up.sh` does not have this problem.
- **A stopped stack can still lose its containers.** A prune or someone else's
  `docker rm` removes stopped containers. The volumes survive, and `up.sh` in that
  worktree recreates the containers on the same data.
- **Two stacks at once on these ports cannot work.** Running two side by side needs
  other ports, other image tags and `SESSION_COOKIE_NAMESPACE`, because cookies on
  `localhost` ignore the port. This skill does one at a time on purpose.
- **Old `k-` tags take disk.** List them with
  `docker images --filter reference='agenticos_*:k-*'` and remove the ones you will not
  return to; the next `up.sh` builds what it no longer finds.
