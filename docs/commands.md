# Commands

This project provides commands via two interfaces: **Make** targets for common
workflows and a **project CLI** for fine-grained control.

## Make commands

Run these from the project root directory.

### Quick start

| Command | Description |
|---------|-------------|
| `make quickstart` | Start Docker, run migrations, create admin user. Does **not** install dependencies — `make install` first |
| `make install` | The whole setup path: `backend/.env` from the example if there is none, backend dependencies with uv, `frontend/node_modules` with bun, and the pre-commit hooks. All of it, because `make check` needs all of it — `db-check` reads the env file, and eslint, prettier, tsc, vitest and next live only in `node_modules`. Both are per-checkout, so this is owed on every clone; an existing `.env` is never overwritten |

### Development

| Command | Description |
|---------|-------------|
| `make run` | Start development server with hot reload |
| `make run-prod` | Start production server (0.0.0.0:8000) |
| `make routes` | Show all registered API routes |
| `make test` | Backend suite plus the 100% gate on the platform layer. Runs across worker processes (`-n auto --maxprocesses 4`); `pytest-cov` combines their data, so the gate is unchanged |
| `make test-cov` | Run tests with coverage report (HTML + terminal). Runs across worker processes like `make test` |
| `make test-agent-frameworks` | The contracts with Pydantic AI, its graph, Harness and Skills alone: Code Mode and its checkpoints, guardrails and reviewers, Skills, nested delegation. No database, under a minute. `.github/workflows/agent-frameworks.yml` runs it against the locked tuple and the newest one the lock allows; see [Dependency updates](branching.md#dependency-updates) |
| `make format` | Auto-format code — ruff on the backend, prettier on the frontend |
| `make lint` | Every static check: ruff, ruff format, ty, vulture, deptry, eslint, prettier, tsc, the guard scripts (backtick, i18n, routes, banner comments), knip's dependency check, and codespell over the whole tree |
| `make lint-backend` / `make lint-frontend` | One half of the above. CI runs them in two different jobs, so either can be run on its own |
| `make dead-code` | Unused functions and methods — vulture at a lower confidence than the `lint` gate, plus knip's full report on the frontend. A report to read, not a gate: on a registry-driven codebase it comes with false positives (a CLI command, a capability hook), so read each before deleting. The same role `dependency-freshness` plays for dependencies. Its one unambiguous half — a package in `package.json` that nothing imports — gates in `lint-frontend` instead (`bun run lint:deps`), because a dependency that survived being unused for months is what motivated it |
| `make lint-spelling` | codespell over every tracked file. The pre-commit hook reads only the files a commit touches, so a misspelling that lands with its file waits there to refuse somebody else's unrelated commit |
| `make lint-precommit` | yamlfmt, zizmor and the `pre-commit-hooks` basics over every tracked file. Same reason as `lint-spelling` — those hooks are per-file, so a `rev:` bump that brings a new rule breaks the tree with nothing noticing. `SKIP` drops the hooks `lint-backend`/`lint-frontend`/`lint-spelling` already gate, so it neither doubles their time nor lets a fixer rewrite a file mid-check |
| `make build-frontend` | `next build`. Type-checks the route tree and fails on a server component that cannot render — which neither tsc nor vitest sees |
| `make desktop-dev` / `make desktop-build` | Open, or package, the desktop shell - a Tauri window around a console you name by address. Needs Rust and the platform webview; `docs/desktop.md` has the rest |
| `make desktop-check` | `bun test` over the pet, then rustfmt, clippy with warnings denied and the shell's Rust tests. Not in `lint` or `check`, because CI has no Rust toolchain yet |
| `make audit` | Audit the locked dependency set for known vulnerabilities. Needs the network — one request per locked distribution — so its last line says which of four states it ended in rather than leaving a red run ambiguous. See below |
| `make sandbox-token` | Generate the sandbox service's own `SANDBOXD_TOKEN` into `backend/.env`, once. `make dev` runs it for you; it never regenerates, because a new token orphans every workspace the service is holding. The connection form offers to store the same value in the vault, so it does not have to be pasted anywhere |
| `make seed-skills-lab` | Build the Skills lab organization on a running stack, for clicking through skill improvement: one skill, `returns-policy`, that several agents share, their test questions and rated chats. Talks to the stack over HTTP, so it creates only what is missing and a second run keeps what people changed. The owner's login and the provider key come from `SKILLS_LAB_EMAIL`, `SKILLS_LAB_PASSWORD` and `SKILLS_LAB_OPENROUTER_KEY`; `SKILLS_LAB_URL` names the stack. `PROBE=v1`, `broad`, `narrow` or `gift` measures one wording of the skill in an organization of its own, and `DROP_PROBES=1` deletes those organizations |
| `make clean` | Remove cache files (__pycache__, .pytest_cache, etc.) |

### Before a pull request

!!! success "`make check` is every CI job except `e2e`"

    The equality is maintained rather than asserted, and
    `backend/tests/test_ci_parity.py` is what keeps it true. It has drifted four
    times.

`.github/workflows/ci.yml` calls these same Make targets rather than repeating
their commands, so a gating job that grows a step `check` does not run fails the
parity test — as does the reverse.

```bash
make check   # lint, test, db-check, test-frontend-cov, build-frontend, docs-build, audit
```

About five minutes, serial, on a warm cache. What it deliberately leaves out:

| Not in `check` | Why, and what to run instead |
|---|---|
| `e2e` | Needs a migrated database, a seeded organization and a running backend: `make dev && make platform-bootstrap && make test-e2e` |
| The image build, publish and Trivy scan | `.github/workflows/images.yml` runs those on a push to `main` and on a `v*` tag, and publishes to GHCR |
| `make test-migrations` | CI cycles the chain against a throwaway `test_db`. On a laptop `alembic downgrade base` points at whatever `backend/.env` says, which is usually the database with your own work in it — `uv run pytest tests/test_migrations.py` asks the same question against a database of its own, and `make test` already runs it |

!!! warning "One gap no command can close"

    CI's `test` job has a Postgres beside it, so `tests/integration/` runs there;
    locally it skips itself when nothing answers on 5432. `make check` says so at
    the end when that happens — run `make docker-db` first if the change is
    anywhere near the database.

### What a red `make audit` means

`make audit` exports what the lockfile resolves to — which is what a deployment
installs — and hands it to `pip-audit`, which asks the vulnerability feed about
each of the 254 locked distributions in turn. `pip-audit` on its own cannot say
which of two very different things went wrong: it exits 1 whether it found an
advisory or died on a `ReadTimeout` reaching for one, and `Security Scan` is a
required check, so one slow answer out of 254 blocks a merge while reading
exactly like a real finding until somebody opens the log
([#855](https://github.com/vstorm-co/agenticos/issues/855)).

`scripts/audit_dependencies.py` stands between the two and **ends every run on
one line**:

```
AUDIT: CLEAN — no known advisories against 254 locked dependencies
AUDIT: VULNERABLE — 6 known advisories in 1 of 254 locked dependencies
AUDIT: NETWORK — unreachable (ReadTimeout) after 3 attempts; no audit was performed
AUDIT: FAILED — pip-audit reached no verdict in 3 attempts and did not say why; no audit was performed
```

| State | Means | What to do |
|---|---|---|
| `CLEAN` | Every locked dependency was audited, none has a known advisory | Nothing |
| `VULNERABLE` | A locked dependency has a known advisory. Ids, fixed versions and CVE aliases are printed above the verdict | Upgrade it |
| `NETWORK` | No audit happened, and the cause was recognisably the network | Re-run |
| `FAILED` | No audit happened, and the cause was not recognised. pip-audit's own output is on stderr | Read that output |

**A line, not an exit code, because make cannot carry one.** GNU Make turns any
failed recipe into its own exit 2, so `make audit` returns 2 for both `VULNERABLE`
and `NETWORK` and there is no target shape that changes that. Anything reading the
result through this interface — the `Security Scan` job included — reads the line:
`make audit | tail -1`, or `make audit 2>&1 | grep '^AUDIT:'`. Inside a GitHub job
the same line is appended to `$GITHUB_STEP_SUMMARY`, so the run's summary page says
which state it was without anyone opening the log.

Invoked directly, `scripts/audit_dependencies.py` does carry it: `0` for `CLEAN`,
`1` for `VULNERABLE`, `75` (`EX_TEMPFAIL`) for `NETWORK` and `FAILED` alike — an
audit that did not happen is never reported green, because an unaudited dependency
set called clean is the same defect facing the other way.

**Every incomplete run is retried, whatever it said.**

`AUDIT_ATTEMPTS` (default 3) with a 5s/10s backoff, and `AUDIT_TIMEOUT` (default 30s)
as the per-request socket timeout, raised from pip-audit's own 15.

Matching a phrase in the output decides only whether the verdict reads `NETWORK` or
`FAILED` — never whether to try again. The two mistakes are not symmetric: re-running
a deterministic failure costs seconds and the same answer, while *not* re-running a
transient one is the false red on a required check that this exists to prevent.

So a failure phrased in words the list does not hold still gets its retries. It just
gets a vaguer name.

Two vocabularies are in that list, because two programs reach for the network: `uv`,
fetching `pip-audit` itself on a cold tool cache, and then `pip-audit`, fetching the
advisories.

### Database

| Command | Description |
|---------|-------------|
| `make db-init` | Start PostgreSQL + create initial migration + apply |
| `make db-migrate` | Create new migration (prompts for message) |
| `make db-upgrade` | Apply pending migrations |
| `make db-check` | `alembic check` — fail if a model change has no migration. Non-destructive (it never downgrades), so unlike `test-migrations` it runs inside `make check`; needs a database at head, and skips rather than fails when none answers on 5432. The vector store's per-collection `rag_<collection>` tables are excluded from the comparison, since nothing models or migrates them — `rag_documents`, which is a model table, is not |
| `make db-downgrade` | Rollback last migration |
| `make db-current` | Show current migration revision |
| `make db-history` | Show full migration history |

### Users

| Command | Description |
|---------|-------------|
| `make create-admin` | Create admin user (interactive) |
| `make user-create` | Create new user (interactive) |
| `make user-list` | List all users |

### Background jobs

The worker runs as one container in the dev stack and starts with `make dev`:

- **`worker`** — `python -m app.worker`, from the backend image. It claims jobs
  from the `background_jobs` table, runs the ingest pool in child processes,
  and fires the deployment's schedules.

Job kinds are declared in `app/worker/jobs.py`, their handlers live in
`app/worker/tasks/` and are bound in `app/worker/handlers.py`, and the
schedules are in `app/worker/schedules.py`. Watch, retry, cancel and resume on
the console's **Admin → System → Background jobs** page, as the deployment's owner.

### Docker (development)

| Command | Description |
|---------|-------------|
| `make docker-up` | Start all backend services |
| `make docker-down` | Stop all services |
| `make docker-logs` | Follow backend logs |
| `make docker-build` | Build backend images |
| `make docker-shell` | Open shell in app container |
| `make docker-frontend` | Start the console (behind the `console` profile in a clone) |
| `make docker-frontend-down` | Stop frontend |
| `make docker-frontend-logs` | Follow frontend logs |
| `make docker-frontend-build` | Build frontend image |
| `make docker-db` | Start only PostgreSQL |
| `make docker-db-stop` | Stop PostgreSQL |
| `make docker-redis` | Start only Redis |
| `make docker-redis-stop` | Stop Redis |

### Docker (production with Traefik)

| Command | Description |
|---------|-------------|
| `make docker-prod` | Start production stack |
| `make docker-prod-down` | Stop production stack |
| `make docker-prod-logs` | Follow production logs |

### Vercel (frontend deployment)

| Command | Description |
|---------|-------------|
| `make vercel-deploy` | Deploy frontend to Vercel |

---

## Project CLI

All project CLI commands are invoked via:

```bash
cd backend
uv run agenticos <group> <command> [options]
```

### Server commands

```bash
uv run agenticos server run              # Start dev server
uv run agenticos server run --reload     # With hot reload
uv run agenticos server run --port 9000  # Custom port
uv run agenticos server routes           # Show all registered routes
```

`--reload` runs uvicorn's reloader under a supervisor of our own
(`backend/cli/reload_supervisor.py`), because uvicorn's is a file watcher and
nothing more: when the kernel kills the worker — an out-of-memory kill is the
realistic way — it neither reaps it nor replaces it, so the reloader carries on
watching while no port is listening. Under the supervisor a worker killed by a
signal is replaced within about five seconds, and one that exited on its own
still waits for the edit that fixes it, which is what `--reload` is for.

It also replaces a worker that is **wedged** — alive, but with an event loop that has
stopped turning, which has no exit code and so looks healthy to every other recovery
path.

The worker reports its loop through uvicorn's `callback_notify` hook once a second,
and a worker silent for fifteen seconds across two consecutive polls is killed and
replaced. About twenty-five seconds from deadlock to serving again.

Two polls rather than one, because `docker pause` and a laptop waking from sleep stop
the supervisor as well as the worker, and the first poll afterwards reads a stale beat
that says nothing.

That is **liveness and not readiness**, on purpose: the beat is a timer callback
rather than a request, so a slow database cannot make a healthy server look wedged.

| | |
|---|---|
| `EVENT_LOOP_WEDGED_AFTER` | Seconds of silence before a worker is replaced. Default `15`; `0` or below switches the check off |

Switch it off while debugging. A breakpoint blocks the event loop and no probe
can tell that from a deadlock, so a worker sitting on one is replaced under you.

The same variable is read by the worker itself, which watches its own event loop
and kills its own process — that is what covers the dev and production stacks,
where there is no supervisor reading a beat from outside. One number, so
switching the check off for a breakpoint switches off both judges.
[Configuration](configuration.md#a-worker-whose-event-loop-has-stopped-turning)
has the whole picture.

`server run` also selects the `websockets-sansio` implementation in both modes.
uvicorn's `auto` picks the legacy one, which fails the handshake against
websockets >=14 with an HTTP 500 — and the dashboard chat is a WebSocket.


### Database commands

```bash
uv run agenticos db init                  # Run all migrations
uv run agenticos db migrate -m "message"  # Create new migration
uv run agenticos db upgrade               # Apply pending migrations
uv run agenticos db upgrade --revision e3f  # Upgrade to specific revision
uv run agenticos db downgrade             # Rollback last migration
uv run agenticos db downgrade --revision base  # Rollback to start
uv run agenticos db current               # Show current revision
uv run agenticos db history               # Show migration history
```

### User commands

```bash
# Create user (interactive prompts for email/password)
uv run agenticos user create

# Create user non-interactively
uv run agenticos user create --email user@example.com --password secret

# Also grant app-admin, which administers the whole deployment
uv run agenticos user create --email admin@example.com --password secret --superuser

# The same thing, as a shortcut
uv run agenticos user create-admin --email admin@example.com --password secret

# List all users
uv run agenticos user list
```

**There is no `--role` and no `set-role`.** A user's authority inside an
organization is a membership row plus the [permission
catalog](reference/permissions.md), granted from Users & Roles in the UI — the
`users.role` column was dropped before the migration chain was squashed. The only privilege this group
can hand out is the global one, and `--superuser` is it. To grant or revoke it
later:

```bash
uv run agenticos cmd create-app-admin user@example.com
uv run agenticos cmd create-app-admin user@example.com --revoke
```

### Custom commands

Custom commands are auto-discovered from `app/commands/`. Run them via:

```bash
uv run agenticos cmd <command-name> [options]
```

`uv run agenticos cmd --help` lists everything the running deployment has.

### Setup and diagnostics

```bash
# An organization, an owner, a model profile and a published agent. Idempotent.
# --org names the organization bootstrap sets up. An account that already
# exists gets one by that name, even if it runs another; its personal
# organization is left alone. Without --org, it is the one the owner lands in.
# A deployment's default organization still opens first at sign-in.
uv run agenticos cmd bootstrap \
    --email owner@example.com --password secret \
    --org "Acme" --provider anthropic --api-key sk-ant-...

# Without a key the agent is created but cannot run
uv run agenticos cmd bootstrap --org "Acme"

# Can this deployment actually run an agent? Database, vault, a usable model,
# and every registered sandbox connection - probed one by one, credential
# included, because `/healthz` is unauthenticated and answers for a service
# holding the wrong token. Then whether background work runs: no worker heard
# from in two minutes, a minute schedule that has not fired for five intervals,
# or a kind of job paused by its circuit breaker fails it.
uv run agenticos cmd doctor

# The same, plus a second sheet: one row per control of a security profile,
# naming the setting that satisfies it or the one that does not. `--` marks a
# control that is genuinely the operator's - volume encryption - which is named
# rather than quietly passed and does not fail the command. Exits non-zero on any
# unmet control, so a client's own CI can gate on it. Evidence, not a
# certification: the HIPAA profile answers §164.312 and nothing else.
uv run agenticos cmd doctor --profile hipaa

# Find published agents that lend a skill their publisher could not reach. The
# publish-time check on skill_ids only guards new publishes; this is the offline
# half, naming versions frozen before it that still hand a private skill to a run.
# It sweeps every version a run can load, not only the current one: each named
# environment's pinned version, each version a non-terminal run (running, or parked
# awaiting approval) still reloads, and each delegate a spec pins - the last only as
# deep as max_depth lets a run reach, so a grandchild past the ceiling is not flagged.
# Report-only - a spec is exported into a client's own git, so unbinding is a person's
# call. Exits non-zero when it finds one, so a cron can gate on it.
uv run agenticos cmd audit-skill-bindings

# Judge again, from the runs they kept, the agents of finished skill checks that an
# older rule judged: one kept before families of criteria shows no families, and
# one kept before "too few questions" existed says its run could not grade every
# answer. It also counts the judge's gradings in a skill session's attempt that
# counted only its check's answers. No model is asked, and a decided check keeps its
# decision. With no --check it sweeps every such check and attempt; repeat --check
# to name some.
# Tracks the stored verdict version, so current incomplete results are not swept
# repeatedly. Only finished attempts are recounted. Missing original access is
# reported as skipped rather than as a successful rejudgement.
uv run agenticos cmd skill-checks-rejudge
uv run agenticos cmd skill-checks-rejudge --check <check-id>

# Recompute the app-admin audit trail's tamper-evidence hash chain and report any
# break. Each entry links to the previous one's hash, so editing, reordering,
# inserting or interior-deleting a row diverges every hash after it; a per-org
# checkpoint catches the newest entries or a whole chain being dropped, which the
# hash walk cannot see. With no --org it checks every chain, including the
# deployment-wide one. Detection, not prevention - a Postgres superuser can drop the
# checkpoint's guard and delete both entries and checkpoint - so a clean run is
# evidence, not proof. Exits non-zero when any chain fails, so a cron can gate on it.
uv run agenticos cmd audit-verify
uv run agenticos cmd audit-verify --org <org-id>

# Print the configuration a data-protection review of this deployment asks for:
# the settings that decide what leaves, every provider and endpoint an agent can
# reach, the credentials held by purpose, the collections and who embeds them,
# the servers on your own network, the MCP servers, sync sources and channel
# bots, where runs are traced and how much content a span carries, how much of
# each store a retention period would reach, and the files under MEDIA_DIR no row
# points at any more. Configuration and counts only - no message text, no
# document, no secret value and no hint of one, so the output is attachable as it
# stands. --older-than is the retention period under consideration, in days.
uv run agenticos cmd data-protection-report
uv run agenticos cmd data-protection-report --older-than 90

# Re-wrap every stored secret under the current master key - the staged rotation
# docs/secrets.md describes. Configure the old and new key side by side in
# VAULT_MASTER_KEYS first; --dry-run fully unseals every stored envelope without
# writing, so failures surface before anything moves. Exits non-zero when any row
# could not move, so a script cannot drop the old key on a partial rotation.
uv run agenticos cmd vault-rotate --dry-run
uv run agenticos cmd vault-rotate

# Install the bundled skills (refund-policy, code-review, incident-report, artifact-pages),
# and refresh copies nobody edited to this release's version. An edited copy is left
# alone unless --replace; --dry-run prints the plan for each skill.
uv run agenticos cmd seed-skills
uv run agenticos cmd seed-skills --org <org-id> --dry-run
uv run agenticos cmd seed-skills --replace

# Sample data for development
uv run agenticos cmd seed --count 10 --clear
```

### Inviting a team, and getting the links out

```bash
# Invitations for several addresses at once, printed as `address  link`.
uv run agenticos cmd invite-members <org-id> ada@example.com grace@example.com

# One role for the batch; `member` unless you say otherwise.
uv run agenticos cmd invite-members <org-id> ada@example.com --role admin

# Whose authority they are created under. Defaults to the organization's first
# owner, and a role gate needs a role to weigh the offered one against.
uv run agenticos cmd invite-members <org-id> ada@example.com --as owner@example.com
```

This exists because of the two halves of an invitation. **Nothing is emailed on a
deployment with no `SMTP_*`**, and the accept token is returned once and stored
nowhere a second read can reach — so the link has to be printed to be passed on at
all. The command says which of the two happened, and one refused address (already
a member, already invited) is reported and skipped rather than costing the rest.

It goes through the same service the UI does, so the role ceiling, the seat cap
and the duplicate checks apply exactly as they do to somebody clicking the button
— including that nobody hands out a role their own does not strictly outrank.

`make platform-bootstrap BOOTSTRAP_API_KEY=sk-...` wraps `bootstrap` with the
migrations it needs. Run `doctor` first when something works locally and not on a
fresh environment — it is faster than reading logs.

### Measuring re-sent tool output

```bash
# How much of one organization's model input is tool output sent again, per agent.
# Sizes, counts and estimates only - never a result's or a request's content.
uv run agenticos cmd tool-output-report --org <org-id> --from 2026-11-01 --to 2026-11-22

# The same figures as JSON, with eval and Builder test runs counted too.
uv run agenticos cmd tool-output-report --org <org-id> --from 2026-11-01 --to 2026-11-22 \
  --include-eval --include-tests --json
```

A tool result stays in a run's history, so every later model request sends it again. The report measures each result as the model received it, after `tool_output_limits`, and counts it once for every request after the one that called it, taken from the run's manifest. It splits the figures by agent and by how the agent binds `tool_output_limits` and `compaction`. It also projects what replacing results over 10,000 characters with a short placeholder after two full sends would save.

The figures are an estimate, and the report says so. Tokens are characters divided by four, and where one tool ran several times in a run its results' positions are averaged. A run is left out of the estimate when it has no manifest, has no conversation to record tool results in, or waited on an approval or a question.

A follow-up run can carry earlier runs' results from the same conversation, and the report shows them apart, as an upper bound. A delegate never adds to its parent, and platform work is not counted under the agent that started it. It marks agents with any compaction, because their figure is overstated.

The report also prices the projection with prompt caching, from the cache reads and writes each request recorded and the catalog price of the model that answered. It compares two rules, each at 10,000 and at 30,000 characters:

- `in_run` packs a result within its run after two full sends. The request that first packs it writes the cache again from the result onwards.
- `cold_turns` packs results from earlier turns of the conversation, and only those before a gap between turns longer than an hour, the cache retention `pack` assumes when a provider documents none. Runs do not record their provider, so for one that keeps its cache for less, such as Anthropic's five minutes, more gaps would be cold and this projection is a lower bound. It overstates only for a model whose settings ask for a retention longer than an hour.

A negative saving means packing would have cost more than it saved. Output, and the extra `read_tool_result` calls a model may make after packing, are not priced.

### Getting a deployment up

```bash
# Docker, one downloaded compose file, four questions, and a running agent.
curl -fsSL https://raw.githubusercontent.com/vstorm-co/agenticos/main/scripts/quickstart.sh | bash
# Only report what this machine is missing.
./scripts/quickstart.sh --check
# Print every command it would run, run none of them.
./scripts/quickstart.sh --dry-run
# Unattended.
./scripts/quickstart.sh --yes --provider anthropic --api-key sk-ant-... --org Acme
```

It is a wrapper around `docker compose up` on the published images (`make dev` in
a clone), `agenticos cmd bootstrap` and `agenticos cmd mcp-registry-sync` —
nothing it does is unavailable by hand, and Docker is the only thing it needs.

### The MCP registry mirror

```bash
# Fill or refresh `mcp_registry_servers` from the bundled snapshot.
uv run agenticos cmd mcp-registry-sync

# Or from the live registry, which is how the mirror moves between deploys.
uv run agenticos cmd mcp-registry-sync --fetch

# Keep rows the registry no longer lists, rather than pruning them.
uv run agenticos cmd mcp-registry-sync --no-prune
```

**`make platform-bootstrap` already loads it**, from the bundled snapshot, so a
first-time setup needs none of this. It is skipped when the table already holds
rows: a re-run of bootstrap must not spend seconds rewriting five thousand
unchanged rows, and refreshing the mirror is this command's job rather than
bootstrap's.

Run it by hand on a deployment that predates the table, or to pick up a newer
snapshot. The sync is idempotent: a second run stamps `synced_at` and changes
nothing else unless the registry did.

Pruning is what removes a delisted server. Without it the mirror only grows and a
dead endpoint stays offerable for ever, so it is on by default and keyed on
`synced_at` rather than on a diff of five thousand ids.

### Channel bots

See [Channels](channels.md) for what each platform supports.

Every command here acts for **one organization**, because a channel bot belongs
to one. `--org <id>` names it, and a deployment with exactly one organization
needs no flag. A deployment with several refuses rather than picking, and lists
them with their ids — guessing would act on somebody else's bots.

```bash
# Register a bot
uv run agenticos cmd channel-add-bot \
    --platform telegram --name "Support" --token <token> --mode jwt_linked

# Mattermost is self-hosted, so its bot carries its own server's address.
# --webhook-secret is the token Mattermost shows when the outgoing webhook is
# created; omit it to use the event stream and expose nothing.
uv run agenticos cmd channel-add-bot \
    --platform mattermost --name "Support" --token <token> \
    --api-base-url https://mattermost.acme.internal \
    --webhook-secret <token-from-mattermost>

# WhatsApp: --token is the permanent access token and --webhook-secret is the
# Meta app secret. You choose the verify token; paste it, with the callback URL
# the bot shows, into the Meta app.
uv run agenticos cmd channel-add-bot \
    --platform whatsapp --name "Support" --token <access-token> \
    --whatsapp-phone-number-id <id> --whatsapp-account-id <id> \
    --whatsapp-verify-token <verify-token> --webhook-secret <app-secret>

# Feishu (cn) or Lark (intl). WebSocket prompts for the App Secret.
# --feishu-transport webhook also asks for the Encrypt Key and Verification Token.
uv run agenticos cmd channel-add-bot \
    --platform feishu --name "Support" --feishu-region cn --feishu-transport websocket \
    --feishu-app-id cli_example --feishu-tenant-key TENANT_KEY
uv run agenticos cmd channel-feishu-check --bot-id UUID

uv run agenticos cmd channel-list-bots
uv run agenticos cmd channel-list-bots --platform telegram

# Send a test message through it - the cheapest proof the token and the
# address are right. --chat-id is a Telegram chat id or a Mattermost channel id.
uv run agenticos cmd channel-test-message --bot-id <uuid> --chat-id <chat> --text "ping"

# Check whether Meta allows a WhatsApp bot to send, without sending.
uv run agenticos cmd channel-whatsapp-health --bot-id <uuid>

# Webhook delivery, or delete the webhook to fall back to polling. Telegram is
# the only platform with an API for this; for Slack and Mattermost the command
# prints the URL to paste into their own settings.
uv run agenticos cmd channel-webhook-register --bot-id <uuid>
uv run agenticos cmd channel-webhook-delete --bot-id <uuid>
```

For a Feishu / Lark webhook bot, `channel-webhook-register` prints the HTTPS URL
for both subscriptions. Set or remove them in the developer console and publish
the change. `channel-webhook-delete` cannot remove them. Neither command changes
the connection mode. For a WebSocket bot, use `channel-feishu-check` instead.

For WhatsApp, a successful test submission means Meta accepted the request.
Check the recipient's device for delivery. If a signed status webhook reports
`failed`, look up the numeric codes in the `whatsapp_status_failed` log event.
Use `channel-whatsapp-health` to check the phone number, WhatsApp Business
Account, business portfolio and app with the bot's token. Reading this report
requires Meta's `whatsapp_business_management` permission. A healthy report
still leaves recipient-specific restrictions to check.

Registering a bot from the CLI is the only way on a deployment with no browser
pointed at it, which is what a Mattermost server behind a VPN usually is.

Access modes are `open`, `whitelist`, `jwt_linked` and `group_only`; `jwt_linked`
answers only chat accounts linked to a member, in a channel as much as in a direct
message. A mention runs as the *sender*, never as the bot, and an unlinked identity
is refused rather than run with no role — see
[Channels](channels.md#what-every-channel-shares).

### RAG commands

All RAG commands are custom commands invoked via `cmd`:

#### Document ingestion

The default collection is `default`. A name whose vector table the models already
declare — `documents`, which prefixed is the ingestion tracking table — is refused
with a 400 rather than aliased onto it; see
[File processing](file-processing.md#vector-storage).

```bash
# Ingest a single file into the default collection
uv run agenticos cmd rag-ingest ./docs/guide.pdf

# Ingest a directory
uv run agenticos cmd rag-ingest ./docs/

# Ingest recursively into a specific collection
uv run agenticos cmd rag-ingest ./docs/ --collection knowledge --recursive

# Ingest with sync mode
uv run agenticos cmd rag-ingest ./docs/ --sync-mode new_only
uv run agenticos cmd rag-ingest ./docs/ --sync-mode update_only

# Skip replacing existing documents
uv run agenticos cmd rag-ingest ./docs/ --no-replace
```

#### Search

```bash
# Search the default collection
uv run agenticos cmd rag-search "what is fastapi"

# Search a specific collection
uv run agenticos cmd rag-search "deployment guide" --collection docs

# Get more results
uv run agenticos cmd rag-search "deployment" --top-k 10
```

#### Collection management

```bash
# List all collections with stats
uv run agenticos cmd rag-collections

# Show overall RAG system statistics
uv run agenticos cmd rag-stats

# Drop a collection (with confirmation)
uv run agenticos cmd rag-drop my_collection

# Drop without confirmation
uv run agenticos cmd rag-drop my_collection --yes

# Clear one of several knowledge bases that share the name
uv run agenticos cmd rag-drop docs --knowledge-base <knowledge-base-id> --yes
```

`rag-drop` clears the knowledge base that holds the name, the way the console's drop
does, and a worker removes the vector table and the stored files after the command
commits. A name that several knowledge bases hold - possibly in different
organizations - is refused, with their ids, until `--knowledge-base` names one; the
table then stays for the others. Unlike the console's drop, it also removes a last
holder's table that holds chunks no base owns.

#### Google Drive sync

```bash
# Sync from Google Drive root
uv run agenticos cmd rag-sync-gdrive --collection docs

# Sync from a specific folder
uv run agenticos cmd rag-sync-gdrive --collection docs --folder-id abc123
```

#### S3/MinIO sync

```bash
# Sync from S3 bucket root
uv run agenticos cmd rag-sync-s3 --collection docs

# Sync from a specific prefix (folder)
uv run agenticos cmd rag-sync-s3 --collection docs --prefix documents/

# Sync from a specific bucket
uv run agenticos cmd rag-sync-s3 --collection docs --bucket my-bucket
```


#### Sync source management

```bash
# List configured sync sources
uv run agenticos cmd rag-sources

# Add a new sync source. `--org` is required and the collection has to be one
# that organization already holds: a sync *writes into* the collection it names,
# so a source pointing at a name nobody owns fails later in a worker, and one
# pointing at another tenant's is an injection rather than a read. The source
# records that organization base; when several of its bases hold the name, name
# one with `--knowledge-base <id>`.
uv run agenticos cmd rag-source-add \
    --name "My Drive" \
    --type gdrive \
    --org 0c8f2b1e-... \
    --collection docs \
    --config '{"folder_id": "abc123"}' \
    --sync-mode new_only \
    --schedule 60

# Remove a sync source
uv run agenticos cmd rag-source-remove <source-id>
uv run agenticos cmd rag-source-remove <source-id> --yes  # Skip confirmation

# Trigger sync for a specific source
uv run agenticos cmd rag-source-sync <source-id>

# Trigger sync for all active sources
uv run agenticos cmd rag-source-sync --all
```

`rag-source-sync` **waits for the syncs it starts**, up to an hour, and says so
while it does. The sync itself runs in a background task, and the command's
process ends when its coroutine returns — so a command that only triggered and
exited was cancelling the work it had just reported as started. Over the API
that task belongs to a long-lived worker and nothing has to wait for it.

## Adding custom commands

Commands are auto-discovered from `app/commands/`. Create a new file:

```python
# app/commands/my_command.py
import click
from app.commands import command, success, error

@command("my-command", help="Description of what this does")
@click.option("--name", "-n", required=True, help="Name parameter")
def my_command(name: str):
    """Your command logic here."""
    success(f"Done: {name}")
```

Run it:

```bash
uv run agenticos cmd my-command --name test
```

For more details, see `docs/adding_features.md`.

## Refreshing the Architect

After upgrading, inspect installed Architect instructions and its AgenticOS guide, then refresh copies nobody edited:

```bash
uv run agenticos cmd refresh-assistant --dry-run
uv run agenticos cmd refresh-assistant --org <org-id>
uv run agenticos cmd refresh-assistant --org <org-id> --replace-edited
```

Omit `--org` to process every organization. The report distinguishes `current`, `update`, `edited` and `untracked`; `--dry-run` writes nothing. `edited` and `untracked` copies are skipped unless `--replace-edited` explicitly replaces organization changes.

Instruction changes create and publish a new agent version, preserving published history, model, budget, capabilities, skills and assistant settings. If other draft fields differ from the published version, the entire refresh is blocked until those changes are published or discarded; the replacement flag does not bypass this check. An assistant that has never been published receives updated draft instructions and still needs a model and publication in the Builder. Missing and archived assistants are skipped. A missing or detached guide is reported without changing skill bindings.

The guide is an ordinary shared skill: refreshing its content and resources increments its version and affects every agent using that copy. Edited guides receive the same protection as edited instructions. Existing copies with unknown provenance remain untracked; the upgrade recognizes only exact instructions previously shipped by AgenticOS. A deployment upgrade does not automatically overwrite an installed Architect: run this command to adopt the new template.

Bulk runs report organizations without an owner as skipped and continue with the remaining organizations. A targeted `--org` run fails explicitly if that organization has no owner.

## Moving MCP bindings to ask before writes

An MCP binding stored before spec version 16 keeps the approval it was saved with, and
a binding set to **Run freely** still runs its server's write tools without asking.
This command moves those bindings to ask before writes:

```bash
uv run agenticos cmd mcp-approvals --dry-run
uv run agenticos cmd mcp-approvals --org <org-id>
uv run agenticos cmd mcp-approvals --published-before 2026-12-01 --skip-agent <agent-id>
```

Nothing changes until it runs, and `--dry-run` writes nothing. Without `--dry-run` it
first shows what it would change, then asks, naming how many agents and versions
change, which routines start waiting for approval, and that this is not undone
automatically. `--yes` skips the question, for a script. Omit `--org` to process every
organization. Agents whose version, draft or affected routines change after the
preview are skipped. Run the command again to review them.

A binding moves when it is set to `none` and one of its allowed tools would then ask:
a tool the server does not mark read-only and that has no approval of its own. A
binding whose server's tools are not known moves too. A binding that allows no tools,
or only read-only ones, stays as it is, and the platform binding already asks before
writes.

A published agent gets a new version, noted "MCP bindings ask before writes (operator
command)", the way an edit in the Builder is published. Its draft takes the same
change and keeps its other unfinished edits. An agent that was never published has
its draft changed. Environments that follow publishes move to the new version; a
pinned environment stays on its version until somebody promotes it. Other members'
private agents are changed too.

Each new version and draft change is made as the
organization's first owner, who can reach every agent, so the version and its
`agent.published` audit entry name them as the publisher; in an organization with no
owner it is made as the agent's own owner. The version's note says the operator's
command made it.

The report lists each agent with the bindings that moved, the active routines that
start waiting for approval, the pinned environments and how many private agents were
changed. Each agent changes on its own, so an agent whose spec publishing refuses is
reported as skipped, with the reason, and the others still move.

Only routines that run the new version are named: one pinned to a version, or on a
pinned environment, keeps running the old one. A routine whose sources were reviewed
stops until its owner reviews them again, because the review covers each binding's
approval; the report and the question name those apart. An archived agent is named
and left alone, since publishing would restore it: restore it, then run the command
again. Stored names are printed with any control character written out.

To leave choices made after the upgrade alone, `--published-before` keeps versions
published, and drafts saved, on or after that date (UTC). A date cannot tell a
deliberate **Run freely** from an old binding published again unchanged, so name
those agents with `--skip-agent`, which can be repeated.

Each organization gets one audit entry, `mcp.bindings_ask_before_writes`, with the
counts and the reason `operator command` and no actor. It names no agent, server or
tool.
