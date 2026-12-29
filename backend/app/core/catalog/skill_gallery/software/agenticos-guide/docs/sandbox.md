# The sandbox

A container an agent can write files in and run commands in.

It is how a run reads the spreadsheet somebody attached, plots something, clones a
repository, or keeps notes between messages.

!!! info "Released managed environments"

    AgenticOS uses the published `pydantic-ai-backend` client and `ghcr.io/vstorm-co/sandboxd` image at version `0.3.0`. Compose pulls the released image; no Git source build is needed. Run the matching daemon version on external hosts before enabling managed Browser or Computer sessions. Keep the frozen Python lock and service image version together when upgrading.

!!! danger "This is the one part of the platform that runs code nobody here wrote"

    Which is why this page spends as much time on what *contains* a sandbox as on
    what is in one.

This page is the whole picture: what runs where, what a session is, which
environments an agent may ask for and how to change them, what isolates one
organization from another, and how long any of it survives.

[Configuration](https://vstorm-co.github.io/agenticos/configuration/#the-services-own-settings) is the
variable-by-variable reference.

Podman deployments use the [manual Docker Compose provider path](https://vstorm-co.github.io/agenticos/deploy/#podman-support),
with an additional override for sandbox socket and workspace permissions. The
quickstart supports Docker; `podman-compose` 1.6.0 is unsupported.

## What runs where

Three processes, and the arrangement is the security model:

```mermaid
flowchart LR
    B["app - the API<br/><i>no docker.sock</i>"] -->|HTTP + SANDBOXD_TOKEN| S["sandboxd<br/><i>holds /var/run/docker.sock</i>"]
    S -->|start a container| D[["the host's Docker daemon"]]
    D --> C["a session's container<br/><i>a sibling of sandboxd, not a child</i>"]
```

- **The API container holds no Docker socket.** That is the whole reason
  `sandboxd` is a separate service rather than a library call: running a container
  requires the daemon, and reaching the daemon is equivalent to root on the host.
- **`sandboxd` holds the socket and asks the _host's_ daemon** to start a
  container. So a sandbox is a **sibling** of `sandboxd`, not a container inside
  it. There is no Docker-in-Docker here, nothing is `--privileged`, and no nested
  daemon runs.
- Which is why the workspace directory is bind-mounted **at the same path on both
  sides**: `sandboxd` creates it, then asks the daemon to mount it, and the daemon
  resolves that path on the host. A named volume, or a path existing only inside
  the `sandboxd` container, is refused with `mounts denied`.

`sandboxd` is the server from [`pydantic-ai-backend`](https://github.com/vstorm-co/pydantic-ai-backend),
shipped as `ghcr.io/vstorm-co/sandboxd`; the backend talks to it over HTTP with
the token in `SANDBOXD_TOKEN`. The other sandbox backends — `daytona`, `e2b`
and `boxd` connections, and `state` — are hosted services and a document in Postgres, and
none of them involves any of the above; neither does the person's own computer
(see [Beyond sandboxd](#beyond-sandboxd)).

`sandboxd` can also run on a machine of its own, away from the API and the
database, as a second connection beside the local one:
[Run sandboxes on their own machine](https://vstorm-co.github.io/agenticos/howto/remote-sandbox/).

### Live project files in the agent sandbox

An opted-in sandboxd 0.2.40 host exposes selected project files inside a private
conversation/run agent container at `/project/<immutable lease UUID>`. The agent
retains its image, packages and own workspace. `PROJECT_DIR` is injected into each
command; relative paths still use the ordinary agent workspace. Project data is
served live through the authenticated gateway, including stored-file projects,
rather than copied into the agent. An explicitly selected project executor remains
a separate option.

Enable the operator-owned `SANDBOXD_FILESYSTEM_GATEWAY_URL` and
`SANDBOXD_FILESYSTEM_EXPORT_IMAGE` together, with retained containers and a durable
workspace root. The exporter image is the same pinned sandboxd version as the SDK.
The gateway URL ends in `/api/v1/project-filesystem` and must be reachable from both
sandboxd and its private helper bridge. A reachable HTTPS API origin works; an
internal Compose hostname such as `api` is not available on that isolated bridge.
`host.docker.internal:<port>` requires an API bound to an interface reachable from
Docker; a production loopback-only published port does not meet that condition.

For Compose, add `-f docker-compose.project-filesystem.yml` after the base and proxy files when enabling live mounts. `scripts/deploy.sh` materializes the same overlay outside the checkout when both settings are present, preserving rollback to older targets, and refuses partial configuration. Only sandboxd receives a separate outbound bridge; the private data network, agent isolation and absence of published supervisor ports remain unchanged.

The feature is disabled until configured. Clients cannot choose host paths, images
or gateway addresses. The helper has no published ports, the agent never joins its
control bridge and receives no FUSE device or extra mount privileges. Existing
unmounted sessions require explicit recovery/recreation, preserving their own files.
Unsupported scopes and providers refuse project commands rather than silently
using different files. A helper restart makes old NFS handles stale and stops the
agent until explicit filesystem recovery; it does not start an empty replacement.

Native project storage requires durable extended attributes and atomic hard links;
verified Linux storage and the database-backed state provider are supported. macOS bind
mounts can refuse the native requirements. Symlinks and ownership changes are not
supported. See [Projects](projects.md#what-an-agent-gets-in-a-project) for live lease
access and the optional explicit project executor.

### The service and the backend move together

The service and the backend's client come from the same `pydantic-ai-backend`
release, and a client calls routes that only its own release serves. So every
compose file pins the image at exactly the version in `backend/uv.lock`, and a
backend test fails when the compose files or the licence inventory name another.
Bump the lock, the compose files and the inventory in one change. A new pin is
a tag the host does not have yet, so `make dev` and `scripts/deploy.sh` pull it
on the next start.

The pin lives in the checkout, not in `AGENTICOS_VERSION`, so a host that pins
or rolls back the backend by hand checks out that release's tag as well
([Pin a release](https://vstorm-co.github.io/agenticos/deploy/#the-images)). An install without a checkout, as
`scripts/quickstart.sh` sets one up, downloads that release's `docker-compose.yml`
instead ([Install](https://vstorm-co.github.io/agenticos/install/)).

The host updater carries a new pin with its release. It refuses an image that
differs from the release's lock, a release that changes the service's volumes,
ports or user, and a live project exporter left on another version
([operator guide](https://github.com/vstorm-co/agenticos/tree/main/deploy/updater#sandbox-service-versions)).

Retained state stays on the host across the change:
moving between 0.3.0 and 0.4.0 with retained containers kept a named
workspace's files, its persistent home and a retained Browser profile in both
directions. Session tokens issued before the service was recreated are refused
afterwards; the platform keeps only session ids and reattaches with the
connection's own token.

A moving tag broke this before (#2484). A cached `sandboxd:0.2` served an older
API than the client spoke, and every command failed as `sandboxd session '…' is
gone`, although the session was alive. The platform now tells the two apart. When
a 404 carries FastAPI's bare `{"detail":"Not Found"}` rather than the service's
own `No such session`, it reads the service's index at `/`. If the index lacks a
route the client needs, the tool call fails and the agent is told:

```text
The sandbox service does not serve /sessions/{session_id}/run,
/sessions/{session_id}/runs/{run_id}/stop - its version does not match this
platform (expected <version>). Run ghcr.io/vstorm-co/sandboxd:<version> and
redeploy it
```

The same check handles a `409` while attaching a session reference saved before
the upgrade: an old service may reject that reference even though the session
still exists. Only a confirmed missing endpoint turns the conflict into a version
mismatch; ordinary conflicts and unavailable indexes keep their original error.

The message leaves out the service's address, which members and the model may
not be allowed to see; the backend logs it as `sandboxd_version_mismatch`. The
session is not reported as lost, but the conversation forgets its recorded
reference to it: an older service refuses to attach to a live session by
reference. The next turn opens the session by name, so after the upgrade the
conversation picks up the same session if the service kept it.

`agenticos cmd doctor` makes the same check against every registered
connection, and names the image to run. Redeploy the stack that runs the
service: `scripts/deploy.sh` in production (it starts the `sandbox` profile when
`SANDBOXD_TOKEN` is set), `make dev` on a laptop. `make prod` leaves the service
alone, because it does not start that profile; on a stack started that way,
pull and recreate it yourself:

```bash
docker compose --env-file backend/.env -f docker-compose-prod.yml --profile sandbox pull sandboxd
docker compose --env-file backend/.env -f docker-compose-prod.yml --profile sandbox up -d sandboxd
```

!!! danger "The token is root-equivalent"

    Whoever holds it can start containers on that host. Treat it as the Docker
    socket it sits in front of.

`make sandbox-token` generates one into `backend/.env` once and leaves it
alone afterwards, because regenerating it orphans every workspace the service is
currently holding. That is also why the service's own dashboard is off (`SANDBOXD_UI_ENABLED: 0`): that page
asks a human to paste the token into a browser.

## A new agent's workspace

A new agent starts with a workspace its organization can publish. The container
workspace from the starter template is kept when the organization has a default
sandbox connection, or when this deployment runs `sandboxd` and the organization has
an owner to register one under — the first publish sets that connection up.
Otherwise the agent starts on the stored `state` workspace: files without a shell,
which needs nothing, so a new agent publishes on a deployment with no sandbox
service.

The capability catalog the Builder starts from and a template install both ask
this per organization, and the answer is kept for a minute. A `sandboxd` that
should answer and does not is logged as `sandbox_service_not_answering`, and the
agent starts on `state`. An agent that is already saved keeps its spec.

A publish refused for want of a sandbox offers a fix beside the reason.
**Switch the workspace to Files** rewrites the draft onto the `state` workspace,
saves it and checks it again. **Stop sharing what this agent cannot share** does the
same for a delegation share list that names a capability the agent no longer holds,
and drops `subagents` from it too, which a delegate never inherits. Neither publishes: that stays a click of its own. The codes travel in the refusal's
`details.fixes` (see [architecture](https://vstorm-co.github.io/agenticos/architecture/#a-refusal-that-names-a-field)).

## A session, and what shares one

!!! abstract "One container per session, never one for everybody"

    What a session's key folds in — scope, organization, backend kind and host —
    is exactly what decides which runs share a container and a directory.

A session is identified by a key the backend derives, and that key is what decides
what is shared:

```
xc-4f2a91c8-7b3e5d10-9c1f…      backend · scope · organization · host · subject
^^                              `x` a container service, `d` a document; `c` the conversation scope
```

The **scope** is a field of the agent's spec — `run`, `conversation`, `channel`,
`user` or `agent`. So `conversation`, the usual choice, means one container and one
directory per chat; `agent` means every run of that agent shares one.

`user` is the signed-in person's own, so a run standing in for somebody has none:
a widget's visitor and a trigger's fire are refused rather than handed the
publisher's or the creator's workspace — unless the trigger
[runs as its creator](concepts.md#unless-its-creator-lets-it-run-as-them).

The key is also the session's **name** on the host — a `sandboxd` session's id, a
Daytona sandbox's name — so every run of a scope opens it by that name: the first
creates it and the others attach, concurrent ones included, and nothing has to
record a provider's own id before the second run can find it.

**Once a session has been opened, a later run only attaches to it.** The workspace
row records it when the run that opened it ends, and the next run asks the host for
that session rather than for the name. A session whose files were purged — swept by
`SANDBOXD_WORKSPACE_TTL`, a host rebuilt — is then reported to the agent as gone,
instead of being quietly replaced by an empty one it would carry on in. The row
forgets it at the end of that run, so the turn after starts a fresh session.

Folded into the key as well: which **backend kind** and which **host** the
workspace lives on. A `state` document and a container's volume are not the same
thing wearing different names, and neither are two `sandboxd` installations —
registering a second host and marking it the organization's default used to move
every existing workspace without anybody editing a spec.

What separates one tenant from another:

- a **container of its own** and a **host directory of its own** per session;
- session keys are `uuid4`-derived, so they are unguessable — the readable
  organization prefix is for reading a dashboard, **not** the boundary;
- the organization check on every row that produces those keys, which is what the
  boundary actually is;
- `tenant` (the organization id) sent when the session opens, which the service
  counts against `SANDBOXD_MAX_SESSIONS_PER_TENANT` (10) inside a pool of
  `SANDBOXD_MAX_SESSIONS` (20) — so one organization cannot take the installation.
  Over the ceiling the service refuses with `already holds 10 of 10`.

### Its clock is the person's { #its-clock-is-the-persons }

A sandbox image keeps UTC. So that `date`, a script's `datetime.now()` and a file's
modification time read the time of the person a run is for, every command the
agent's tools run there - the shell, code execution, the coding agent, computer
use's desktop - gets `TZ` set to one IANA zone, chosen when the run starts:

1. the agent's own `time_zone`, when it names a zone rather than `system` or `user`;
2. the person's zone: what their browser reported for this chat, or the one saved
   on their account;
3. the deployment's [`TIMEZONE`](https://vstorm-co.github.io/agenticos/configuration/), `UTC` unless an operator sets it.

The zone travels on each command, not with the container: `sandboxd` takes no
container settings from a client, and one session can serve runs for people in
different zones. A command that sets `TZ` itself keeps its own. Only a name spelled
as the tz database spells it is used, since the container's zone files are
case-sensitive and an unknown `TZ` reads as UTC without a word. The person's own
computer is left alone; it already keeps their time.

The [web browser](https://vstorm-co.github.io/agenticos/reference/capabilities/#browser-automation) reports the same zone
when its own `timezone` is empty. A browser or desktop kept open with a private
chat is not opened by the run, so it keeps its own clock.

## Which environments an agent may ask for

**Two runtimes ship, and they are defined in this repository** —
`backend/app/core/catalog/sandbox_runtimes.json`:

|                   | `workbench` — 1.93 GB, built in about 65 s on a warm host                                                                                |
| ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| Built on          | `python:3.12-slim`                                                                                                                       |
| Languages         | Python 3.12; Node 24.19.0 LTS with npm 11 and `tsx` for TypeScript                                                                       |
| Coding agents     | Claude Code 2.1.288 and Codex 0.160.0, for the [coding agent](https://vstorm-co.github.io/agenticos/reference/capabilities/#coding-agent)                                    |
| Tools             | `git`, `curl`, `ripgrep`, `fd`, `jq`, `less`, `procps`, `unzip`, `zip`, `uv`, `pdftotext`/`pdfinfo`                                      |
| Reading           | **liteparse** (`lit`) — PDFs and images to text or markdown, OCR included; `poppler-utils` for the fast text-layer path and a page count |
| Documents         | `pypdf`, `python-docx`, `openpyxl`, `python-pptx`, `reportlab`; **LibreOffice** headless for conversion and the legacy formats           |
| Data              | `pandas`, `duckdb`, `tabulate`                                                                                                           |
| Charts and images | `matplotlib` (Agg), `pillow`                                                                                                             |
| Web               | `httpx`, `requests`, `beautifulsoup4`, `lxml`, `markdownify`                                                                             |
| Other             | `pyyaml`                                                                                                                                 |
| Memory            | 2 GiB                                                                                                                                    |
| Network           | yes                                                                                                                                      |

|          | `desktop` — for [computer use](https://vstorm-co.github.io/agenticos/reference/capabilities/#computer-use)                        |
| -------- | --------------------------------------------------------------------------------------------- |
| Built on | `python:3.12-slim`                                                                            |
| Desktop  | Xvfb on display `:0`, XFCE, Firefox ESR; `xdotool` and `scrot`, which drive and photograph it |
| Tools    | `git`, `curl`, `jq`, `procps`, `unzip`                                                        |
| Memory   | 2 GiB                                                                                         |
| Network  | yes, so the browser on it can open a page                                                     |

Two rather than eight, and the reason is `prewarm`: the service builds **every**
entry of its allowlist when it starts, so eight aliases is eight `pip install`s in
a start-up nobody is watching, eight images cached on the host, and an agent asked
to read a PDF getting whichever alias its spec happened to name. `workbench` is
built to be the answer to _write and run some code, read what the user attached,
plot it, fetch a page_, and it is first, so it is what an agent naming no runtime
gets.

`desktop` is the one thing `workbench` cannot be: a screen for an agent
with `computer_use` to look at and click on. Its desktop starts on the run's first
screenshot, not with the container.

Until #1040 this catalogue was `BUILTIN_RUNTIMES` from the sandbox library:
fifteen recipes, of which a `sandboxd` started by this project allowed three. It
also meant that adding a package to one image was a release of a dependency, a
version bump and a pin.

### What is in it, and what is deliberately not

Measured on `python:3.12-slim` (205 MB), arm64:

- **liteparse comes from `pip`, and that is the whole answer.** The wheel is
  13.8 MB, carries the Rust binary and the `lit` CLI, has **no Python
  dependencies**, and bundles OCR — measured at 1.3 s for a one-page PDF with OCR
  and 79 ms for a PNG. So `cargo install` (a Rust toolchain), the npm package (a
  second copy of the same binary) and the WASM build (for browsers) all buy
  nothing here.
- **LibreOffice, at +683 MB, and it is worth it.** It buys three things nothing
  else here does: `lit` can read the legacy `.doc`, `.xls` and `.ppt` formats,
  which is what a business user actually attaches; `soffice --headless
--convert-to pdf deck.pptx` renders a deck the agent built with `python-pptx`,
  which is how a presentation becomes something a person can open; and
  `--convert-to png` turns a slide into an image the agent can read back and
  _look at_, since `read_file` is multimodal here. About a second per document
  after the first. Writer and Calc are +135 MB of that 683 and are in for one
  reason: office conversion that worked for presentations and not for documents
  would be an exception in the product and an exception in the prompt.
- **It only works because the runtime is _built_.** LibreOffice creates a user
  profile on first run, so it needs a real account with a writable home — which
  the builder makes when `SANDBOXD_SANDBOX_UID` is set (`useradd --uid 10001
--create-home`). Run the same image as a bare uid with no passwd entry and
  every conversion fails with `User installation could not be completed`. That is
  also why a ready-made `image` runtime cannot simply add LibreOffice: the two
  decisions are one decision.
- **Node from nodejs.org, not from apt.** Debian's `nodejs npm` is +398 MB and
  ships npm 9; the official tarball is +239 MB _and_ current — and Node 20, which
  this recipe first pinned, has been end-of-life since April 2026. The arch is
  detected in the command, because the same catalogue builds on amd64 and arm64.
- **`poppler-utils` (+67 MB) beside liteparse, not instead of it.** `lit` is the
  better reader — layout, tables, markdown — and `pdftotext` is the faster one on a
  PDF that already has text: a 120-page book in under a second. `pdfinfo` is why it
  is really here, because a page count in milliseconds is what turns "extract this
  book" into a plan.
- **OCR is the cost that matters, and it is measured.** `lit` OCRs only pages with
  no text layer, so 120 generated pages cost a fraction of a second — but a
  _scanned_ page costs **8.8 s**, so a 300-page scan is about 44 minutes against a
  300-second command ceiling: killed, with nothing to show. `--target-pages 1-40`
  bounds it (three scanned pages in 1.6 s), and `--no-ocr` on a scan **succeeds and
  returns 179 bytes** — a silent near-empty answer, which is the worse of the two
  failures. Both are in the briefing below, because this is exactly the request a
  user makes: "summarise this book".
- **No `build-essential` (+94 MB) and no `scikit-learn`/`scipy` (~200 MB).** Both
  are `uv pip install` away on a runtime that has a network. The cost of leaving
  them out is a first-time install; the cost of baking them in is paid by every
  host at every start-up.
- **`requests` beside `httpx`, and `tabulate` beside `pandas`**, at half a
  megabyte between them: a model writes `import requests` and `df.to_markdown()`
  from muscle memory, and neither is worth a failed script and a retry.
- **`tzdata` and `fonts-dejavu-core`** are in the apt layer because `python:slim`
  has neither, so `zoneinfo` raises and `PIL.ImageDraw.text` cannot load a font —
  both verified before and after.
- **`env_vars` rather than a habit.** `MPLBACKEND=Agg`, `PYTHONUTF8=1`,
  `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1` are properties of the image;
  a run that has to remember them is a run that will not.

### The model is told all of this

A container is useless to an agent that does not know what is in it.

Before #1040 an agent asked for a chart would `import plotly`, and one handed a PDF
would write its own extractor beside the `lit` that reads it — each learning
otherwise by failing inside somebody's request.

**And it is told how to work, not only what is installed.**

The instruction that earns its place is the one nothing else can teach: _do not
read a large file to look through it_. Extract it once to a text file, `rg -n` for
the places that matter, `sed -n '400,460p'` to read one.

A book is thousands of lines and an answer needs tens of them. A model that pulls
the whole thing into its own context spends the run's budget on pages nobody asked
about. The same paragraph carries the two OCR traps above, because a scanned book
is where both of them land at once.

So every run on a runtime this deployment ships has a paragraph appended to its
instructions: which runtime it got, the package list, the `lit` line, what
`soffice` converts, the one gap (no C compiler), and whether it has a network.

It is **composed from the catalogue**, not written beside it. `runtime_briefing`
reads the package list off the definition, so a package added to the file reaches
the prompt in the same edit that reaches the image. Only what cannot be derived is
prose, in the entry's `briefing` list.

Two consequences worth knowing:

- It is appended **per run**, the way a channel binding's prompt is, because which
  runtime a run gets is resolved from the spec, the connection and the host as the
  run starts. The published spec is left alone.
- An alias this deployment does **not** ship gets no paragraph. A host started with
  an allowlist of its own is not one whose images we can honestly describe, and a
  prompt that guesses is worse than a prompt that is silent.

### Changing it

```bash
$EDITOR backend/app/core/catalog/sandbox_runtimes.json
make sandbox-runtimes          # writes SANDBOXD_RUNTIMES into all three compose files
docker compose up -d sandboxd  # prewarm rebuilds what the list now names
```

An entry is one of two shapes, never both:

```json
{
  "alias": "workbench",
  "description": "What it is for - shown in the connection dialog",
  "base_image": "python:3.12-slim",
  "setup_commands": [
    "apt-get update && apt-get install -y --no-install-recommends git"
  ],
  "packages": ["pillow"],
  "mem_limit": "2g",
  "needs_network": true
}
```

| Field            |                                                                           |
| ---------------- | ------------------------------------------------------------------------- |
| `alias`          | What a spec names. Lower case, `[a-z][a-z0-9-]*`                          |
| `description`    | Shown in the connection dialog's `Default runtime`. Say what it is _for_  |
| `image`          | A ready-made image. Starts in the time a pull takes, and installs nothing |
| `base_image`     | Built once on first use and cached after — the shape that can install     |
| `setup_commands` | Shell at build time, before the packages: an apt layer, an installer      |
| `packages`       | `pip`, installed at build time. Needs a `base_image`                      |
| `env_vars`       | Set in every container on this runtime — `MPLBACKEND`, `PYTHONUTF8`       |
| `briefing`       | Sentences the model is told that cannot be derived from the fields above  |
| `mem_limit`      | Docker's own syntax (`2g`). Absent, `SANDBOXD_MEM_LIMIT` applies          |
| `needs_network`  | Whether a **session** on it gets a network. A build always has one        |

Four things the file will not let you get wrong, or that will bite if you skip
this section:

- **`image` and `base_image` are exclusive**, and a `packages` or
  `setup_commands` list on an `image` entry is refused at import. Accepted, it
  would be a runtime whose packages are in the catalogue, in the compose file, and
  not in the container.
- **The first entry is the default** for an agent whose spec names no runtime, so
  the order of the file is load-bearing.
- **`network_mode` is not inherited.** `SANDBOXD_NETWORK_MODE` is service-wide and
  every shipped compose file sets it to `none`, so an entry that installs anything
  at run time needs a network of its own. `needs_network` is that decision, made
  once where the packages are rather than remembered per compose file; missed, the
  failure is an agent whose `uv pip install` times out.
- **A malformed entry stops the deployment**, deliberately — the catalogue is
  validated at import rather than at first use, because a picker with a hole in it
  is discovered by a user.

### Why the value is also in the compose files

`SANDBOXD_RUNTIMES` is the **only** channel the service accepts runtimes on. A
compose file cannot call a command, so the value there is a generated copy, and
the only question worth answering is whether it can drift:
`backend/tests/test_sandbox_runtime_catalog.py` fails when one has, naming the
file and telling you to run `make sandbox-runtimes`.

Generated _into_ a tracked file rather than read from a side file at start-up,
because `docker compose up` has to work without generating anything first — the
alternative is a deployment silently taking the library's own default allowlist.

And it is not a form in the product. `PUT /policy` changes ceilings and lifetimes
at run time and deliberately refuses the _membership_ of this list, along with
`network_mode`, `oci_runtime`, `sandbox_uid`, `work_dir` and `persist_containers`:
naming an image is a decision about isolation, and the service token is held by an
application rather than by whoever runs the host. Changing the list is a restart.

### Two lists in the product, answering different questions

The **connection dialog's** `Default runtime` offers this catalogue — what the
compose files gave the service — populated before any host has been asked, and
marked once one has answered. The **agent Builder's** `Runtime` offers what the
service on that connection _actually_ allows, read live from it, so an alias it
names is one the next tool call will accept. Where the two disagree the second is
right: a host can have been started with a different allowlist, and a deployment
that generated its own is exactly the case worth not dropping.

**Which is why the host is asked before the connection is saved, and why the service
`make dev` starts can be asked with no key at all.**

Adding that one is the commonest path through the dialog, and it names no vault key
until submission — so there was nothing to test with, and an outdated local service
could be registered with a default runtime its first tool call refuses.

!!! danger "A probe with no key falls back to `SANDBOXD_TOKEN` for two addresses only"

    The two this project's own compose file uses. That token starts containers on
    whatever host accepts it, and a probe must never be a way to send it somewhere
    new.

Every other address is asked with a key from the vault, and only when an operator
presses the button.

## When a container appears

**On the first workspace operation: a tool the agent calls there, or a file
somebody attached being staged into it.** The agent's skills are written into the
workspace at that moment, just before the operation runs, and not while the run is
prepared, so a turn that never uses the sandbox opens no session and starts no
container. A turn that does use it finds the skills on disk already. A session
list can still show a sandbox whose activity log holds only writes: one that had a
file attached and then sat unused.

## What was done in one, and where that record lives

**In this platform's own table, `sandbox_operations` — not in the service.**

The service keeps an activity log of its own, and it is a 200-entry ring buffer in
that process's memory. What it dropped could not be asked for, a conversation
worked in all day had lost its morning, and restarting `sandboxd` lost every log on
the host. Nothing outside that process ever saw the entries (#1061).

Every workspace call already passes through this application — the run calls us, we
call the service — so the record is ours to make.

`RecordingWorkspace` wraps the workspace the run works in, which is why adding a
ninth tool cannot forget to record. It records what reached the sandbox — `read`,
`write`, `ls_info`, `mkdir`, `remove` and `execute` — so a tool that is several
operations shows as each of them: an `edit_file` is a `read` and a `write`, a
`glob` or a `grep` the `execute` of the `find` or `grep` it ran. `exists` and
`stat` are questions rather than operations, and a log full of them would bury the
writes somebody came to read.

It carries two facts the service never could, and they are the two an audit
actually asks for: **which agent, and which run**. Both are `SET NULL` on delete,
because the record of what happened has to outlive the agent that was deleted
afterwards.

!!! warning "A path, never a payload"

    `write` records the path and that it succeeded. `execute` records the command
    and never its output — a nonzero exit is recorded as a failure with its numeric
    status (`exit 2`), the one safe fact about a failed command. `read` records the
    path and a byte count.

    These rows are readable by everyone who can see the sandbox, so a log carrying
    contents would be a way to *read* an agent's work rather than an audit of it —
    the same line the service draws, drawn again here.

    The one line about the outcome is written by us, never quoted from below: a
    shell's message *is* the command's output (#423).

Rows land when the run's transaction commits, because they are written into the
run's own session rather than a connection per tool call. So a turn's operations
appear together, a second or so after the turn ends.

The dashboard row's live ticker still reads the service's buffer for exactly that
reason: it answers mid-turn, where the record answers a week later.

`GET /api/v1/sandbox-connections/operations` pages it, and its filters narrow the
**query**: the dialog's search, its operation filter and its failed-only switch are
requests, so a pager over three hundred operations has something to page to.

## When a build is paid for

`prewarm` is on, so the allowlist is pulled and built in the background **as the
service starts** rather than inside somebody's first request — a build is ten
seconds and upwards. Images are cached, so a host pays once.

A deploy builds them even earlier. `scripts/deploy.sh` runs the library's
`python -m pydantic_ai_backends.remote.prepare` in a one-off container of the new
sandboxd image, before the old service is replaced. A release that changes a
runtime therefore pays for the build while the old service is still serving.
Before this, on 2026-10-18 the first sandboxed chat after such a release waited
minutes, and every session request answered 409 until the build was done. A
build that fails is tried three times there and twice at start-up. A runtime
still not built is built on demand, as before, and the deploy log names it.

While a session waits on such a build, the chat says so above the composer:
"Preparing the sandbox". Opening waits up to ten minutes for it, not the 30
seconds of an ordinary request.

What is left to wait for: a runtime the deploy could not prepare, and a host
whose image cache was cleared. `SANDBOXD_PERSIST_CONTAINERS: true` then removes
most of the rest — a closed session keeps its container, so the next session on
that workspace starts without a build and with whatever the agent installed last
time still installed.

## Isolation, plainly

What holds:

- the sandbox cannot see the Docker socket; only `sandboxd` can;
- no network at all unless the runtime asks for one, and both shipped runtimes do;
- 2 CPUs, 512 processes and a 64 MiB `tmpfs` at `/tmp` per sandbox, plus
  `SANDBOXD_EXECUTE_TIMEOUT` (300 s) on every command and
  `SANDBOXD_MAX_READ_BYTES` (100 MiB in Compose) on every read;
- `SANDBOXD_SANDBOX_UID: 10001` — a sandbox runs as an unprivileged user rather
  than as root, and every file an agent writes is owned by that uid on the host. It
  **has to be the service's own uid**: opening a session `chown`s the workspace to
  this user, and an unprivileged `sandboxd` can only do that for itself, so a
  different number fails at the first session rather than at start-up. It applies
  to a runtime this deployment _builds_ — a ready-made image has no such account
  and no virtualenv, so an agent inside one could install nothing.

What remains, stated rather than implied:

1. **The service token is root-equivalent.** See above.
2. **Escaping the container is escaping to the host.** Ordinary `runc`;
   `oci_runtime` can name a sandboxed one (gVisor's `runsc`) where a deployment
   wants that trade.
3. **A runtime with a network can reach ports published on the host.**
   `docker-compose.yml` publishes Postgres and Redis for local development, with
   `postgres/postgres`; `docker-compose-prod.yml` publishes neither.

!!! warning "A laptop caveat, but check it before copying the local compose file"

    `docker-compose.yml` publishes Postgres and Redis with `postgres/postgres`,
    and both shipped runtimes have a network. On a shared host that is
    reachable from inside a sandbox; `docker-compose-prod.yml` publishes neither.

## What the file browser shows, and what it leaves out

**Documents** (`/documents`) lists what an agent is keeping **for a person**, which is not the
same set as what is on the volume. Three prefixes are dropped from every listing a
person reads - the list of every file, one folder's files, a conversation's panel,
and the file counts:

- `skills/` — a skill's body and its resources, written at the start of every run
  that has both skills and a workspace. They are needed there: a resource is a
  script the shell runs, and `collect_changes` diffs these files into a proposal
  somebody accepts. They were removed once because the listing was mostly them,
  which was the right complaint about the wrong thing (#1064).
- the spill directory — where a tool's overflowing output was written.
- `.agenticos/` — a coding task's events and the session the next one continues.

So are the folders a toolchain fills, wherever they sit: `.venv`, `venv`,
`node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`,
`.tox`, `.git`, `.next` and `.cache`. A coding agent that set up one FastAPI app
put a thousand of them on the page, among the dozen files it wrote.

A count has to drop them too, or a workspace reporting four files where one is
visible is a count nobody can check.
**All files** groups what is left by the workspace that holds it, newest first,
under the conversation it belongs to: loose files and attachments as rows, each
top-level folder as one row naming its first files, and a link to the folder for
the rest. The newest files are previewed above the groups, and a search lists its
matches flat.

### Whose workspace it is, and who else can see it

Two answers, and the table carries both.

`access_label` is the **scope** in words — "everybody who talks to this agent",
"whoever is in that conversation". It names nobody, which is exactly the question
an operator has about an agent-scoped workspace six people share.

So the row also carries `owner_name`: an account's email, or the platform id of an
owner who arrived through a channel and has no account here. It is drawn as words
and never as a link, because half of them are not accounts to link to. And it is
null for every scope but `user`, which is the only one that records an owner at all
— three of the four honestly have none, and the column says so rather than
repeating the scope.

### A file says who put it there

`uploads/` is where an attachment lands, so a path under it is a file **a person
attached**, and anything else is the agent's own work. It is offered as a filter
and said on the tile.

It is the only signal available: a host records no author, and neither does the
state document. Its limit follows from that — an agent writing into `uploads/`
itself is indistinguishable from a person, and nothing stops it.

### Listing a container costs round trips, so two things are bounded

The archive's `ls` reads one directory, so the listing asks the host for its
`tree` instead: one request, walked breadth-first on the host's own disk, six
levels deep at most, stopping at 2,000 entries — because a host holding a
`node_modules` must not turn one workspace into ten thousand rows.

**Both bounds are reported.** A workspace's page says plainly that this is not
every file, because a tree that stops without saying so is one somebody reads as
everything the agent is keeping.

A directory that will not answer is skipped, and the listing reports itself
incomplete. Only the _root_ refusing makes the workspace unreadable, because one folder the agent chmod'ed away is not a
host nobody can read.

And an image's thumbnail is a `read_bytes` for that file: the suffix and the size
are checked off the listing entry before anything is fetched, and one request draws
at most 24. Past that a tile keeps the glyph.

A _stored_ workspace pays neither — its files and their bytes are a column of the
row the listing already read.

The chat's **Files** panel and a workspace's own listing draw their tiles the
way **All files** does: the first lines of a stored text file, and an image as a
thumbnail within the same bound.

### Downloading a folder as a zip { #downloading-a-folder-as-a-zip }

The chat's **Files** panel has **Download as .zip** for the whole workspace, and a
download button on each folder. Both call
`GET /api/v1/conversations/{id}/workspace/archive?path=<folder>` (an empty `path` is
the whole workspace), which is authorised the same way as `/workspace/raw`: by
reading the conversation. So a person the chat was shared with can download a
folder of it, and nobody else can.

The zip holds what the panel shows. The prefixes and tooling folders listed above
(`.git`, `node_modules`, `.venv`, ...) are left out. The listing for a zip goes 64
levels deep, not six, because a repository is deeper than a page of tiles, and asks
the host for up to 100,000 entries, because the host lists the hidden folders too.
The files are under one top folder named after the folder that was downloaded.

Folders are entries of their own, so an empty folder, such as one unpacked from an
attached archive, is in the zip too. An empty folder downloaded on its own is a zip
holding just that folder, not a 404: the panel shows it, so the download gives what
was shown. A folder the panel does not show is a 404.

A backslash, a `%` or a control character in a file's name is percent-encoded in the
zip (`a\b` becomes `a%5Cb`), because an unpacker on Windows reads a backslash as a
folder separator.

It is listed in full before the first byte is sent. A folder with more than
`WORKSPACE_ARCHIVE_MAX_ENTRIES` entries (files and folders, the top folder included,
as an attached archive's are counted) or more than `WORKSPACE_ARCHIVE_MAX_BYTES`, or
one the host could not list completely, is refused with a 413; a zip that is missing
files without saying so would be worse. The files are then read and streamed one at
a time.

A file that cannot be read after the download has started is left out and named,
with the host's reason, in a `NOT-INCLUDED.txt` in the zip's top folder
(`_NOT-INCLUDED.txt` if the folder has a file of that name). That is a file deleted
since the listing, or one larger than the host's own read limit
(`SANDBOXD_MAX_READ_BYTES`, 100 MiB in Compose by default). If the host stops answering, or the
files grow past the byte limit after the listing, the stream stops, and the download
is incomplete and will not open.

A folder on this computer, in the desktop app, has no such button: it is already a
folder on this computer.

Archives go the other way too: a `.zip` or `.tar.gz` attached to a chat is
unpacked into `uploads/` — see [Archives](https://vstorm-co.github.io/agenticos/file-processing/#archives).

## Live app previews { #live-app-previews }

An agent that builds a web app can show it running, in a **Preview** tab beside
the chat, and the person can use it there while the agent keeps editing. The
agent starts the dev server with `execute`, detached, then calls `open_preview`
with the port. The tab follows the server: a change the dev server reloads, the
preview reloads too.

It is off three times over, and all three have to be on:

- The deployment sets `SANDBOX_PREVIEW_BASE_URL`, a site with a wildcard host;
  see [Configuration](https://vstorm-co.github.io/agenticos/configuration/#agent-workspaces).
- `sandboxd` runs with `SANDBOXD_PREVIEWS_ENABLED=true`. It is off there by
  default, and `sandboxd` refuses every preview until it is set.
- The agent's Sandbox binding turns on **Live app previews**
  (`dev_server_preview`). Publish refuses it on the `state` backend and on a
  deployment without the setting.

!!! warning "The sandbox service has to support previews too"

    The preview relay is a `sandboxd` feature, and the `sandboxd` this release
    ships with does not have it yet. Until it does, `open_preview` tells the
    agent previews are not available on this sandbox service, and the agent
    tells the person how to run the app instead. Daytona, E2B and boxd
    connections are not supported.

**Where a preview works.** Only in web chat, in a conversation that has its own
container: a `service` workspace with `conversation` scope, outside a project,
not an isolated run. Anywhere else, the agent is told previews are shown only
in web chat. One preview is open per conversation's sandbox. Opening another
replaces the first once `sandboxd` has taken the new port; a port it does not
serve leaves the open preview as it is, and the agent is told which ports it
serves. A preview stays open for `SANDBOX_PREVIEW_TTL_SECONDS`, an hour by
default, and ends earlier when the sandbox stops or sleeps, or someone closes
it from the tab. A dev server that stops listening shows as an error, and the
tab shows the app again once the server answers on its port.

**Who sees it.** People who can take a turn in that conversation, signed in to
the console. The tab never holds the console's session: it gets a one-minute
link, which the preview host exchanges for a cookie of its own, valid on that
one host. Every request through that cookie checks again that the person is
still a member with a live sign-in and still has the conversation, and that the
preview is still open. A positive check is reused for five seconds, because a
dev server's first load is hundreds of requests. A request still in progress
is checked again every 30 seconds: one waiting on a slow first compile, a
response still streaming, such as an event stream, and an open WebSocket. Access
lost before the app answers shows a page; after that, the response is cut off.
An API key cannot open a preview, and an impersonation session cannot open,
list or close one.

**What the app gets, and what it does not.** Each preview has a host of its own
on the preview site, and that site is on a registrable domain apart from the
console's, so no console cookie reaches a preview. The preview's own sign-in
cookie is valid on its one host. The previews share one site, though: a page's
script can set a cookie for the whole preview site, and other previews then
receive it, so an app should keep secrets out of its cookies.

Before a request reaches the dev server, the API takes its own cookie out of
`Cookie`, so the app gets back only the cookies it set. It removes
`Authorization`, the API key header and anything addressed to `sandboxd`, and it
sends `Origin` as `http://localhost:<port>`, the address the app is given as
its host, so a framework that compares the two accepts a form post. A WebSocket
gets the same cookies and `Origin`.

The API refuses a request or WebSocket that
another site's page started. A page that sends no referrer sends `Origin: null`
with its form posts; the browser's `Sec-Fetch-Site` header, which no page can
set, tells the preview's own posts, which pass, from another site's.

From the answer it removes cookies set for a wider domain, refuses a redirect
to another site, marks the response `private` and removes caching headers meant
for a CDN alone, such as `CDN-Cache-Control` and `Surrogate-Control`, so a
shared cache stores none of it. The app can be framed only by the console.

**Limits.** A request body or a WebSocket message is at most 8 MiB, and the
request headers 16 KiB. One API process relays 16 requests and WebSockets of a
preview at a time; more wait up to 15 seconds for a turn, then get a 429 with
`Retry-After`, or a WebSocket close with code 1013. Once the request body is
sent, the app has 120 seconds to start an answer. A response or an upload that
breaks off is aborted, not ended, so neither side takes half a file for a whole
one.

## How long anything survives

Files live on the host, at `{SANDBOXD_WORKSPACE_ROOT}/{session_id}/workspace` —
`/tmp/agenticos-sandbox-workspaces` locally, `/var/lib/agenticos/sandbox-workspaces`
on the dev server and in production. That bind mount is also what makes the
product's Files panel possible: reading a workspace never starts a container.

|                             | Setting                            | What happens                                                                                                  |
| --------------------------- | ---------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| An idle session             | `SANDBOXD_IDLE_TIMEOUT` 1800 s     | The container is closed and reaped. **The files stay**                                                        |
| A stopped container         | `SANDBOXD_CONTAINER_TTL` 86400 s   | What the session installed — the build, the wheels, `node_modules` — is reclaimed. The workspace is untouched |
| The workspace directory     | `SANDBOXD_WORKSPACE_TTL` **unset** | Kept **indefinitely**                                                                                         |
| The record of what was done | `OPERATION_RETENTION_DAYS` 30      | The daily `sandbox-log-sweep` deletes the rows. The files are untouched                                       |

The last row is the library's default and it is deliberate — the notes and scripts
are the work, and an agent's user expects them next week.

!!! info "Disk use only grows"

    Nothing sweeps a workspace whose conversation nobody will open again. Set
    `SANDBOXD_WORKSPACE_TTL` to whatever your retention policy says and the files
    older than it go.

`/tmp` is cleared by a reboot on a laptop; `/var/lib` is not.

Deleting a conversation purges its workspace through the product, so this is about
what nobody deletes rather than about what they do.

That purge does not depend on the provider answering at that moment. The
deletion writes a tombstone naming each remote sandbox in the same transaction,
and a destroy removes the tombstone once the provider confirms it. When the
sandbox host is down, a Daytona key is rejected, or the worker restarts in
between, the worker's `sandbox-destroy-retry` sweep tries again. The pause
doubles each time, from 2 minutes up to 6 hours, until the destroy succeeds. A
Daytona sandbox has no TTL behind it, so this is the only thing that ends one.

A connection that is switched off still has its sandboxes destroyed, because
off stops new work and not the bill. A connection with tombstones left cannot
be deleted: the tombstones would go with it, and they are the only record of
what is still running on the provider. When the sweep can never succeed - the
connection's credential was deleted or revoked - delete the sandboxes in the
provider's console. Then delete the connection again and confirm that you did:
its tombstones are forgotten, and how many goes in the audit log.

## Beyond sandboxd { #beyond-sandboxd }

Two more places a run's sandbox tools can work, each with the same tools and
none of the containment above.

**An E2B connection.** A sandbox connection of kind `e2b` runs sandboxes on the
organization's own [E2B](https://e2b.dev) account: its API key is the
connection's vault secret, and the connection's default runtime names an E2B
template - empty for E2B's default, `desktop` for the template computer use
drives. Every create, attach and destroy is made with that key, never with an
`E2B_API_KEY` the deployment's process happens to have, so each organization's
sandboxes run, and are billed, on its own account. A sandbox is paused at the end
of its hour rather than killed, so a longer-scoped workspace keeps its files, and
the destroy sweep ends it as it ends a Daytona one.

**An OpenSandbox connection.** Select `opensandbox` in **Settings → Sandboxes → Connections**, enter the backend-reachable server URL, choose that server’s API key from the vault, [stored for that URL](https://vstorm-co.github.io/agenticos/secrets/#where-a-key-may-be-sent), and set a sandbox image such as `python:3.12-slim`. The image needs a POSIX shell and basic file tools. The server is operated separately; both Docker and Kubernetes deployments are supported. Follow the [OpenSandbox server configuration](https://open-sandbox.ai/getting-started/configuration). Use server/execd `release-1.2.0` or later compatible releases; execd must be at least 1.1.1 for command output. AgenticOS uses SDK 1.2 with retries disabled for commands and creation.

Press **Test server and image** to create one disposable sandbox, check its shell and remove it. This explicit test can pull the image and use server capacity; opening the form never creates one. Publish an agent with the existing sandbox capability on this connection; the file and shell tools and workspace sharing scopes work as before. The connection default holds image references up to 512 characters; an agent’s optional runtime override remains limited to 64.

**Secure Access** is optional and requires OpenSandbox’s Kubernetes ingress gateway. Docker rejects this mode. The setting applies to new workspaces; changing it never recreates existing files. Reset or move a workspace explicitly to change its mode. AgenticOS always uses the authenticated API-server proxy. This protects endpoint access, not workload containment or egress. The API key controls every sandbox on that server: organizations sharing a server do not gain separate server credentials or runtime isolation merely by creating separate AgenticOS connections. Operators must isolate the server, Docker socket, workloads and networks; use separate servers where a shared server is outside the trust boundary. Keep the API on a private network or behind authenticated TLS, and do not expose sandbox endpoints publicly.

A later turn attaches to its recorded workspace. A missing or unreachable workspace is refused; its ref is retained rather than silently replaced with empty files. Reset explicitly after recovering any files. Closing a turn releases HTTP clients, while the workspace survives according to its scope; explicit cleanup uses the existing durable destroy queue. Keep its connection and vault key until pending cleanup succeeds. AgenticOS does not enumerate all sandboxes on an OpenSandbox server; sandboxd-specific session/limit panels do not describe this provider.

Validation for this integration covered the Docker lifecycle, file persistence, reattachment, missing-workspace refusal and cleanup on server/execd 1.2.0.

Local OpenShift 5.0.0 validation also exercised Kubernetes BatchSandbox, Secure Access, shell probing and file persistence on server/controller/execd/gateway 1.2.1. Conversation deletion needs the cleanup-order fix described in the [Kubernetes guide](https://vstorm-co.github.io/agenticos/kubernetes/#oidc-and-sandbox-configuration); released 1.80.0 leaves remote workspaces behind. Agent tools can read/write files, but the console workspace archive API does not browse or download OpenSandbox files.

 Downgrading migration `0317_opensandbox_connections.py` is refused while OpenSandbox connections or runtime names longer than 64 characters remain.

**A boxd connection.** A sandbox connection of kind `boxd` runs each workspace
in its own [boxd](https://boxd.sh/?ref=agenticos) machine, a Linux virtual
machine with its own disk, on the organization's own boxd account. Create an API
key for the boxd organization, store it in the vault, and select `boxd` in
**Settings → Sandboxes → Connections**. The connection's default runtime names a
boxd snapshot new machines start from; empty starts from boxd's default image.
Every create, attach and delete is made with that key, never with a
`BOXD_API_KEY` the deployment's process has or the credential of a boxd machine
the deployment itself runs in, so each organization's machines run, and are
billed, in its own boxd organization.

Every machine is created isolated: it has no route to the organization's other
boxd machines and holds no boxd credential. AgenticOS refuses to attach to or
delete a machine that is not isolated, so a tampered reference cannot point an
agent at another machine. Machines are named `agenticos-` and a random suffix.
Save a default snapshot from a machine on no named boxd network: a machine made
from a snapshot keeps the networks of the machine it was saved from, and
AgenticOS refuses a machine on one, so every turn on that connection fails.

A machine keeps its files between turns; when it is idle, the boxd
organization's own settings suspend or hibernate it, and the next command wakes
it. A later turn attaches to its recorded machine. As with OpenSandbox, a
missing machine is refused and its reference is kept rather than replaced with
an empty machine, and one found stopped is started again. A `run`-scoped
workspace's machine is deleted when the run ends, and deleting a conversation
deletes its machine through the destroy queue above.

Computer use's sandbox
desktop is not offered on this connection, because its runtime names a snapshot
rather than the `desktop` runtime. The agent's tools read and write the files;
the console's Files panel and the sandboxd session panels do not describe this
provider.

**The person's own computer.** In the [desktop app](desktop.md#work-on-this-computer)
a chat can work in a folder on the computer it runs on. The tools reach it
through the app's connection to the server, and the app - not this server -
refuses any folder or mode the person did not grant; writes run under Seatbelt on
macOS or bubblewrap on Linux. Only a person's own chats, and triggers that act as
their creator, reach their computer; a run waits up to ten minutes for it to
connect. Nothing of it is kept here: there is no workspace row and no session to
reap.

## Recap

- The API container **holds no Docker socket**. `sandboxd` does, and a sandbox is
  its sibling rather than a container inside it.
- A **session key** folds in scope, organization, backend kind and host — which is
  precisely what decides who shares a container.
- A **new agent starts on a workspace its organization can publish**: the container
  one where a connection exists or can be set up, `state` otherwise.
- **Two runtimes ship**, `workbench` and `desktop`, and the model is told what is in
  the one it runs on, composed from the same catalogue that built it.
- The record of what an agent did lives in **this platform's table**, holds a path
  and never a payload, and outlives the agent.
- **E2B and the person's own computer** are sandboxes too: one on the
  organization's own key, the other held to what the person granted on it.
- **Files are kept indefinitely** unless you set `SANDBOXD_WORKSPACE_TTL`. Disk use
  only grows.

The `state` backend counts its files, directories and the SHA-256 digest kept for each file against its storage ceiling, including the final concurrent merge. Lowering the setting below an existing document still allows that document to shrink.

If individually accepted snapshots cannot fit together, the shared document stays unchanged and the later snapshot is committed as a recovery copy in **Documents**. The run records a failure with the recovery workspace ID; a project mutation returns a conflict instead of success. Project copies require both view and use access. A source foreign key removes each copy when its source is deleted, including concurrent erasure.

The workbench briefing tells agents that commands run under POSIX `/bin/sh`, not Bash. For example, `mkdir -p sources inbox notes` creates three folders; `{sources,inbox,notes}` is not expanded by this shell. The active executor keeps its own working folder. With live project access, `PROJECT_DIR` points at `/project/<lease UUID>`; use that path for shared project files. The user home (`~`) is outside those files. Each command starts a new process, so shell variables and changes of directory do not carry into the next call. Agents are instructed to inspect failures and verify files before reporting success.

## Browser and desktop conversation lifetimes { #conversation-environments }

`browser_use` and `computer_use` configure `session_lifetime` (`run` or `conversation`) and `session_idle_seconds` (60–86400). Missing fields in existing stored bindings retain `run`; publishing an old spec does not silently enable longer billing. New console bindings explicitly select `conversation` with 900 seconds, and authors can change that choice. The deployment's `CONVERSATION_ENVIRONMENT_MAX_IDLE_SECONDS` caps the effective idle period, shown in the panel. `CONVERSATION_ENVIRONMENTS_PER_USER` bounds each person's outstanding environments, including known remote resources awaiting cleanup.

Retention applies to ordinary, authenticated private web chat. API, channel, eval and paired-device behavior keeps its existing contract. No resource starts before explicit **Open** or the first actual tool use. A manually prepared environment is adopted only under current owner, membership, agent-run and connection authority. Shared writable chat access does not grant another person's private browser. Instructions-only republishing can reuse an unchanged binding's exact target; changed connection, credential, project generation or execution target requires a new environment. A project desktop must use the selected authorized executor and its actual working directory, never a fabricated run or an expired project-files lease.

Each live remote browser keeps a continuously attached CDP owner enforcing the request policy, even when every panel and agent observer detaches. Its isolated context uses Chromium `disposeOnDetach`: loss of the owning API/worker process or transport ends that browser rather than leaving page JavaScript running without the egress guard. After restart the system reports the original target as expired; it never creates a replacement from a saved URL or cookies. Desktop reuse likewise verifies the original provider reference and directory before attaching. A separate E2B desktop remains a separate screen, not a claim to be the shell workspace.

Physical driver leases serialize manual and agent input, including private views sharing an executor or remote computer. Heartbeats protect active work; lost authority or a stale token blocks further input. Explicit End revokes admission before durable cleanup runs. Idle sweeps and cleanup jobs retain sealed provider handles after parent deletion and retry failed disposal. Before downgrading `0376_conversation_environments.py`, end environments and drain cleanup; the migration refuses to discard a live resource journal.

Browser contexts are isolated per owner and conversation. A desktop follows its configured workspace or project scope: an agent-scoped or otherwise shared executor has a shared physical GUI. The driver lease serializes control; it does not make that shared desktop private. An owner-only menu protects who can attach this chat's view, not the screen content of a deliberately shared executor.

Taking control, actual manual input and giving control back count as activity. Passive frames and human-control heartbeats do not extend the idle deadline; an active agent driver protects ongoing work. Legacy run-mode browsing without a manually prepared target keeps its existing per-turn browser and URL/cookie checkpoint behavior. A manually prepared run-mode target instead preserves its exact live DOM until a run that uses it ends.

An authorized browser viewer fits an idle page to the actual panel width, height and pixel density. A short exclusive physical driver lease protects each fit, without granting human input or extending idle expiry. While an agent or another viewer controls the page, fitting waits for an authoritative idle state; the image keeps its proportions in the meantime. Physical desktop screens are not resized. The toolbar names who controls the view and shows text actions for taking over and handing control back.

A retained sandbox desktop requires a conversation-, user-, agent- or project-scoped container-backed executor. Existing run-lifetime desktops using ephemeral run/channel executors keep their original per-run factory and cannot be opened manually between runs. End and idle expiry close the owned view and control session; they do not destroy a shared daemon or workspace container, whose lifecycle follows its own configuration. Owned browser contexts and separate E2B desktops are disposed.

A private Docker desktop can keep its own [project file path](projects.md#what-an-agent-gets-in-a-project)
after an agent run ends. A command in the agent workspace can prepare this desktop.
Direct project file tools work without opening it. File access leaves the idle
deadline unchanged. Ending the desktop revokes the path.

## State after browser and desktop sleep

Compose gives each project its own managed-browser bridge, named `${COMPOSE_PROJECT_NAME}_browser_sessions`. `AGENTICOS_BROWSER_NETWORK` overrides that name for both the network and sandboxd runtimes. Use a distinct bridge for each deployment.

Before downgrading `0387_private_browser_profiles.py`, forget all saved browser profiles and let their remote cleanup jobs finish. The downgrade refuses while any profile receipt remains, including one awaiting remote deletion.

Persistence is opt-in on sandboxd: enable `SANDBOXD_PERSIST_BROWSER_PROFILES` with a durable `SANDBOXD_WORKSPACE_ROOT`. The shipped compose files enable that flag; AgenticOS still requires `BROWSER_SANDBOX_ENABLED`. Persistent modes require one sandboxd process to own the workspace root.

The managed browser keeps a private, encrypted Chromium profile across GUI sleep: cookies, local storage and IndexedDB. Its encryption key is sealed in the person's Vault scope. User scope remains per person **per agent**, matching executor files rather than sharing one browser across all agents. The logical identity follows the executor's conversation, user or agent scope, additionally partitioned by person and connection. Without a Sandbox capability it defaults to the conversation. Run/channel scopes and shared project or editable shared conversations use ephemeral profiles without saved personal sign-ins.

An expired live target never wakes on a read. Open the environment explicitly to start a new generation from its stored profile. Do not rely on unsaved forms, JavaScript memory or running processes surviving GUI sleep. Closing one conversation's environment closes its own tabs; another conversation using the same private profile remains available. Closing the panel only detaches the viewer.

Existing explicitly remembered sign-ins seed the first new empty private profile only. Later starts preserve the profile's current logout state instead of importing old login cookies again. If the initial preparation fails before that first import, sign in manually on retry. Forgetting a saved sign-in revokes all of your managed profiles in that organization, preventing the old archive from restoring it. Cleanup receipts survive owner deletion and provider outages until remote erasure succeeds.

For desktop runtimes, `SANDBOXD_PERSIST_DESKTOP_HOME=true` preserves HOME and application settings separately from `/workspace`. The runtime catalogue declares the writable `home_path`; the shipped desktop uses `/home/agent`. This data follows the executor's existing sharing scope: an agent or project desktop is shared, including its application settings. Project files keep their separate authorization and mount.

Desktop HOME is kept outside the Files workspace and its downloads/archives, so application configuration is not silently published as an agent file.

Managed Browser and Desktop can run on a remote sandboxd host. Register its service URL and Vault token under Connections → Sandboxes. Both use the agent’s selected service Sandbox connection; without one, Browser uses the organization’s default. Local service detection is an optional setup convenience, not a requirement.

The Builder reads the selected host’s authenticated policy without creating a container. It distinguishes an unavailable host from a missing browser or desktop runtime. An allowed runtime means it can be started on demand, not that a GUI is already running. Managed Built in needs no DevTools URL or separate browser key. An explicit approved CDP endpoint remains editable under Advanced settings and selects the legacy browser route.

### Testing an unpublished local build

Build the SDK wheel in its checkout with `uv build --wheel`. Set `BACKEND_WHEEL` to its absolute path and `SDK_CHECKOUT` to the SDK checkout. Run the following from AgenticOS `backend/` after its normal dependency sync. The separate sandboxd environment installs the SDK lockfile’s `server` and `docker` extras, including profile encryption via `cryptography`. Overlay the exact wheel with `--no-deps` in both environments: installing it must not re-resolve or upgrade the application’s Pydantic AI dependencies. Keep existing sandboxd settings and credentials in its environment.

```bash
uv pip install --python .venv/bin/python --reinstall --no-deps "$BACKEND_WHEEL"
UV_PROJECT_ENVIRONMENT=/tmp/agenticos-local-sandboxd \
  uv sync --project "$SDK_CHECKOUT" --locked --no-dev --extra server --extra docker
uv pip install --python /tmp/agenticos-local-sandboxd/bin/python --reinstall --no-deps "$BACKEND_WHEEL"
/tmp/agenticos-local-sandboxd/bin/python -c "import cryptography, docker; print(cryptography.__version__)"
/tmp/agenticos-local-sandboxd/bin/python -m pydantic_ai_backends.remote.server
```

Launch the API and worker with their existing commands using `.venv/bin/python`, or set `UV_NO_SYNC=1` when using `uv run`. A normal sync reinstalls the published dependency from `uv.lock` (currently 0.2.40), replacing the local build. Do not change the lockfile to an unpublished version. Restart sandboxd with its own environment’s Python after installing the same wheel; do not run two persistent servers against one workspace root.
