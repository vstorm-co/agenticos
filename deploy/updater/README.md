# Local Compose updates

The optional updater lets a deployment administrator prepare, schedule and apply
published AgenticOS releases from **Administration → Deployment**. It runs on the
Docker host, outside the application checkout. Recreating the API container does
not interrupt it. Nothing installs or updates automatically when this code lands.

## Supported deployments

Use a single Linux host with systemd, Python 3.12 or later at `/usr/bin/python3`,
Docker Engine 24+ and Compose 2.24+. The host must have Git, access to GitHub/GHCR,
a clean AgenticOS production checkout, a running `app`, `worker` and `db`, and
local media storage. Configure a working production backend and frontend first.
The checkout's owner must be able to write its Git metadata. Keep the updater's
program and configuration root-owned: the API must not be able to modify them.

The helper preserves the repository's nginx/Traefik overlays and configured
sandbox, browser and visual-render profiles. It refuses remote workers, external
file storage, removed services and changes to infrastructure image versions,
except `sandboxd` moving with its client ([Sandbox service versions](#sandbox-service-versions)).
Custom Compose overlays, multiple API hosts, external databases and custom
storage require your deployment pipeline instead. Set `UPDATE_PIPELINE_URL` to
an HTTPS pipeline page to expose a link; the API does not trigger that pipeline.

## One-time operator setup

Review this code and your backup/recovery procedure first. From the production
checkout, explicitly install the service (replace the path and project name):

```bash
sudo /usr/bin/python3 deploy/updater/install.py \
  --app-dir /srv/agenticos --backend-project agenticos --api-gid 1000 --proxy nginx
```

Choose `--proxy traefik` when the existing deployment uses Traefik, including
when it was selected only through `make prod PROXY=traefik`. The proxy choice is
persisted in the root-owned updater configuration.

This copies the helper to `/opt/agenticos-updater`, installs its systemd unit and
starts the helper. It does **not** restart or update AgenticOS. The default GID
matches the production API image; use the actual container group if customized.
The installer refuses a `--proxy` that differs from `PROXY` in `backend/.env`,
and the helper refuses to run if the two drift apart later (`proxy_mismatch`):
recreating the services with the other proxy's files would take the site offline.

Add `UPDATE_STATE_DIR=/run/agenticos-updater` to `backend/.env`. `make prod` and
`scripts/deploy.sh` then include `docker-compose-prod.updater.yml` on every
deploy; without it, a pipeline deploy recreates the API without the socket and
the console's panel shows the updater as not connected again. (`scripts/deploy.sh`
also adds the overlay when the helper's socket exists.) Apply it on the next
intentional backend restart, keeping your proxy overlays, profiles and project
name. For the default nginx setup:

```bash
docker compose --env-file backend/.env -p agenticos \
  -f docker-compose-prod.yml -f docker-compose-prod.updater.yml up -d
```

A host deployed by a pipeline (for example `.github/workflows/deploy.yml`) can
use both: the pipeline deploys `main` commits, the panel installs releases. A
release the helper prepared is refused at apply time (`checkout_changed`) if a
pipeline deploy moved the checkout in between; prepare it again.

### Not for the desktop app

A workspace the desktop app runs on a Mac or Windows computer has no systemd and
no production checkout, so this helper does not apply. Update the desktop app,
then use **Update local workspace…** in its menu: it pulls the version the app
ships, backs up the database, files and keys, and restarts. The app marks the
stack with `UPDATE_MANAGED_BY=desktop`, and the console panel shows that path.

The overlay mounts only the updater runtime directory **read-only** into API and
worker containers and configures `UPDATE_AGENT_SOCKET`. It never mounts the Docker
socket into the API. The root helper accepts requests only through a local Unix
socket (group access, no TCP listener). App-admin API endpoints accept a validated
version, operation ID and schedule, not commands, image URLs or filesystem paths.
Treat app-admin access and access to that socket as deployment authority.

## What the buttons do

1. **Prepare update** verifies a stable published GitHub release, checks that its
   tag belongs to upstream main and is newer than the checked-out version,
   validates Compose configuration and storage, checks free space, pulls images,
   pins their digests and takes a preliminary backup. It does not deploy.
2. **Update now** or **Schedule** starts the same operation. Scheduling supports
   the next seven days and survives helper restarts. Ready/scheduled operations
   can be cancelled; an executing migration cannot.
3. Admission closes for HTTP work, new agent runs and worker job claims. Existing
   runs, claimed jobs and voice calls get up to 15 minutes to finish. No active
   work is force-killed to satisfy that deadline.
4. API and worker stop before the final backup. The helper switches to the
   prepared commit, persists `AGENTICOS_VERSION`, runs migrations explicitly,
   starts the pinned images and checks container health and API dependency
   readiness. Only then does admission reopen.

Preparation time and downtime depend on image downloads, active work, database
size and migrations. The panel gives a qualitative estimate, not a guaranteed
maintenance duration. During API recreation the panel may temporarily reconnect;
progress remains on the host and is available again when the API returns.

## Sandbox service versions

`sandboxd` ships with the backend's sandbox client. Every compose file pins
`ghcr.io/vstorm-co/sandboxd:<version>` at the `pydantic-ai-backend` version in
`backend/uv.lock`, so a release that moves the client moves the image too. The
helper carries the new image only when all of these hold:

- The image is `ghcr.io/vstorm-co/sandboxd:<major>.<minor>.<patch>`, and that
  version equals `pydantic-ai-backend` in the release's `backend/uv.lock`.
- The service keeps its `volumes`, `ports` and `user`. They decide where
  workspaces, desktop homes and browser profiles live and who owns them.
- `SANDBOXD_FILESYSTEM_EXPORT_IMAGE`, when set, names the same image.

The updater compares `backend/.env` with the prepared copy before draining
requests and again after the final backup. If they differ, it reports
`checkout_changed` and restarts the previous services if it stopped them.
Prepare again with the new settings.

Anything else is refused with `infrastructure_change_requires_pipeline`, and so
is a release whose `sandboxd` image differs from its own lock. With live project
files configured (`SANDBOXD_FILESYSTEM_GATEWAY_URL` and
`SANDBOXD_FILESYSTEM_EXPORT_IMAGE`), the helper adds the same network overlay as
`scripts/deploy.sh`. One of the two settings alone is refused with
`unsupported_configuration`.

Prepare pulls the sandboxd image and records its repository digest in the
operation and the Compose override. It never starts the new image. If live
project files are enabled, the override pins the exporter to the same digest.
Compare the recorded digest with a trusted source before approving the update.
Pinning keeps the prepared content stable but does not authenticate its publisher.
Only Update now or a scheduled update starts the service. It builds missing
runtimes on startup, which can delay the first sandbox session.
If an older helper prepared an update without a sandboxd digest, cancel it
and prepare it again before updating a sandbox host.

| From release | `pydantic-ai-backend` and `sandboxd` |
|---|---|
| 1.97.0 | 0.3.0 |
| 1.94.0 | 0.2.40 |
| 1.29.2 | 0.2.39 |
| 1.23.0 | 0.2.37 |

`git show vX.Y.Z:docker-compose-prod.yml` names the image of any other release.
A host that runs the `sandbox` profile without the `browser` profile cannot cross
from a release before 1.97.0 to 1.97.0 or later with the helper: `browser-egress`
joins its services there. Deploy that step with `scripts/deploy.sh`.

### Releasing a new sandboxd version

1. Bump `pydantic-ai-backend` in `backend/uv.lock`, the `sandboxd` image in every
   compose file, the `SANDBOXD_FILESYSTEM_EXPORT_IMAGE` examples and the licence
   inventory in one change. `backend/tests/test_sandboxd_compat.py` fails when
   they differ.
2. Do not change the service's volumes, ports or user in the same release. Keep
   its bind mounts on absolute host paths: the helper resolves a relative one
   against two different checkouts, so it would refuse every later update.
3. Under `### Upgrading` in the changelog, name the new version. Tell hosts with
   live project files to set `SANDBOXD_FILESYSTEM_EXPORT_IMAGE` to it before they
   prepare, and hosts with a remote sandbox host to upgrade that host first
   ([Run sandboxes on another host](https://github.com/vstorm-co/agenticos/blob/main/docs/howto/remote-sandbox.md#upgrade-with-the-deployment)).

### Returning to the previous sandboxd

The helper never installs an older release. To go back after a release that moved
`sandboxd`:

1. Recover the database and media as described in
   [Backups and recovery](#backups-and-recovery) if the release migrated.
2. If live project files are on, set `SANDBOXD_FILESYSTEM_EXPORT_IMAGE` in
   `backend/.env` to the previous release's `sandboxd` image.
3. Run `scripts/deploy.sh <the previous release tag's commit>` as its header
   describes. It checks out that commit, whose compose files name the previous
   `sandboxd` and whose lock names the matching client, pins its images and
   keeps your proxy overlays and profiles.

Retained sandbox state stays on the host: the helper's backups leave out
`SANDBOX_WORKSPACE_ROOT`, and neither direction changes it. Moving between
`sandboxd` 0.3.0 and 0.4.0 with retained containers was checked in both
directions:

- A named workspace reattached by its session id, and files written under
  either version stayed readable.
- A persistent home (the mount `SANDBOXD_PERSIST_DESKTOP_HOME` gives a desktop)
  kept what was written to it under either version. The check used a light
  runtime with the same home mount, not the full desktop image.
- A retained Browser profile came back with the cookies set under either version.
- A session or Browser token issued before the service was recreated is refused
  afterwards (401 for a session, 401 or 403 for Browser). AgenticOS keeps only
  session ids and the connection's own token, so its sessions reattach; another
  client reattaches with the service token to get a new one.

Other version pairs were not checked; check yours on a disposable host first.

## Backups and recovery

`/var/lib/agenticos-updater/backups/<operation-id>/{prepared,final}` contains the
PostgreSQL custom-format dump, local media, private environment copy and restore
metadata. The final backup is taken with application writers stopped. Backups do
not include external storage, external sandbox contents or an independent copy
of the Docker host. Keep your existing off-host backup policy.

State and private audit records remain in `/var/lib/agenticos-updater`; runtime
control and socket are in `/run/agenticos-updater`. Operation state restores
maintenance after a host restart. Missing/unreadable control state on a configured
API refuses new work while admin, authentication and health paths remain usable.
The audit records the authenticated administrator ID and closed action parameters;
it does not record configuration contents or command output.

Before migration starts, a failed final backup attempts to restart the existing
API/worker and reopen admission. Once checkout/migration starts, any failure
leaves admission closed. A helper restart during execution also marks the
operation interrupted; it never guesses that a partially applied migration is
safe to repeat. An operator must inspect `journalctl -u agenticos-updater`, the
operation and backups, recover the database/media and previous images if needed,
and verify readiness. There is no automatic database downgrade or destructive
restore button. Clear maintenance only after that verification, by atomically
setting `requires_recovery` to false in the root-owned operation state and
restarting the helper. Never clear it merely to dismiss an error in the UI.

Backups and prepared worktrees are retained until the operator removes them.
Monitor disk usage and remove only completed operations no longer needed for
recovery, including their Git worktree registrations. The helper reserves space
for preparation/final backups plus 4 GiB, but this is an estimate, not a storage
quota or backup retention policy.

## Verification scope

Scoped tests exercise the actual state machine against Docker/Git boundary
doubles, including migration failure, backup failure, scheduling and interrupted
recovery. They do not execute a production update. Validate the complete flow on
a disposable deployment with your own restore procedure before enabling it on a
production host.
