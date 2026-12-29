# sandbox — files and a shell

A workspace an agent works in: reads, writes, and on a container-backed backend a
real shell. The tools come from
[`pydantic-ai-backend`](https://github.com/vstorm-co/pydantic-ai-backend); what
lives here is which backend an agent gets, who shares it, and what it refuses.

For an uploaded PDF with a readable `.pdf.txt` companion, `read_file` returns
the requested lines of extracted text. If the companion is unavailable, the
console uses its native PDF reader.

## Why this is not `code_execution` with more features

`code_execution` is a Python evaluator with no network, no filesystem and a
restricted standard library. That restriction is what makes it safe to grant to
anything and what makes it useless for reading a report or keeping a script.

They coexist rather than one replacing the other, and the reason is not
politeness about stored specs. `code_execution` needs no infrastructure at all,
so it works on a deployment that will never run a container — and the `state`
backend here has no shell, so on the install most people have, an agent granted
both **computes with one and remembers with the other**. Neither is a subset.

Replacing `code_execution` would also have changed what a capability id *means*
for every already-published spec: after an upgrade, `code_execution` could have
meant a Docker shell for an agent nobody touched.

## What this deliberately does not do

**Choose an image, a mount, a network mode or a ceiling.** A spec names a
backend and at most a runtime *alias*. Specs are authored in a browser by anyone
holding `edit` on an agent; one that could name a container image could name one
whose entrypoint bind-mounts `/`. Everything behind the alias is the operator's,
enforced by the service's own allowlist rather than by trust.

**Ask for approval.** The library ships a permission checker with an `ask`
action; nothing here ever produces one. `ask` is an in-run `await` that dies with
the socket, while this platform's `ApprovalGate` persists a row, mails somebody,
parks the run and resumes it. So the division is: **the ruleset denies, the
platform asks.** `_permissions.py` has the detail.

**Offer background shells.** Four more tools and a process left running in a
sandbox nobody watches finish. Not offered, so not a configuration somebody
arrives at by accident.

**Open its own workspace.** Opening one reads and writes the database, and a
capability is built inside `build_agent`, which holds no session. The runner
resolves it and passes it through `resources`; see `app/services/sandbox_workspace.py`.

## The part that is a policy, not a setting

`session_scope` decides who shares files with whom. `agent` scope means any user
of the agent reads what another user wrote — a deliberate crossing of a boundary
between people in one organization. It ships without a separate grant, so the
consequence is made *visible* instead: a warning at the field, a file panel that
says whose workspace it is rather than "this conversation's files", and an audit
entry naming who set it.

`_identity.py` is where that becomes mechanical. Two things there are worth not
undoing: a user id is hashed rather than sanitised, because dropping the
characters a session id forbids maps `a.b` and `ab` onto one workspace — one
person reading another's files — and a scope with nothing to key on raises rather
than falling back to a broader one, because the fallback would be silent.


`backend: local` selects the person’s paired computer. It stores no machine path
or native grant in the agent spec. Each desktop conversation supplies its own
approved target; a missing selection is refused before any cloud sandbox opens.
The Builder clears container connection/runtime fields for this backend. Local
access is personal to a conversation; it cannot publish as an agent-shared workspace.

## Shared file notices

An agent that read a shared file can otherwise keep working from an obsolete
copy after another member edits it. With `PROJECT_STALE_FILE_NOTICES=true`,
a run checks up to 20 recently accessed project files before a model request.
The record follows the project ID, storage generation and canonical path. A
notice names the path, omits the contents and preserves the file's authority
up to the user's own level.
The hook belongs to the run so it also covers project tools used without a
sandbox. It stays off by default, because each check adds 20-400 ms to a model
request. See `docs/projects.md#what-a-check-costs`.

## Selecting a project during a run

`select_project_workspace` selects shared Project files for the current run;
`null` clears selection. Commands and generic relative file paths keep the
selected executor, initially the agent's own. A mount-enabled private Docker
executor receives `PROJECT_DIR=/project/<run-lease-id>` for live access without
copying. `select_execution_target` explicitly chooses the Project's own runtime.
The runner injects a selector
port and owns the routing workspace. Tools never query the database themselves.
The original workspace still holds private attachments, skill staging and output
spills; selecting a project copies none of them into shared storage. Apps that
read the run workspace retain that executor's namespace.

The service checks live organization membership, project use access and workspace
transfer state for every operation, and attaches and flushes project storage in that
operation's transaction. Mount RPC acknowledgements follow committed writes;
leases expire and are revoked when the run stops or selection changes. The
agent keeps its toolchain even for a stored-files Project. Such a Project has
no separate command executor. Unsupported hosts and shared executor scopes
refuse live mount admission explicitly. Existing Sandbox write and shell approval settings stay
in force. Publisher fallbacks and anonymous callers cannot select projects.
Routines cannot widen their reviewed project source, and isolated evals receive
no selector port. The selected id is saved in paused run state, never inferred
from chat text or a tool result supplied by the model. A new turn starts fresh.

## Showing a running app

`dev_server_preview` adds `open_preview` (`_preview.py`). The tool holds no
database session and no sandboxd client: the runner passes a
`SandboxPreviewPort` through `resources` only for a web chat on its own
`service` container, and without one the tool tells the agent where previews
work. Registration, access and the preview host are in
`app/services/sandbox_preview/`; the reasons are in
`docs/design/sandbox-dev-server-previews.md`.

The agent starts the server itself, detached, with `execute`. A supervised
background process is still not offered here; the server lives and dies with
the container.

## Whose clock a container keeps

Every command a run starts in a container gets `TZ` set to the run's one zone,
resolved once by `prompt_variables.run_time_zone`: the agent's own `time_zone`
when it names one, else the zone the person's surface reported or their account
saves, else the deployment's `TIMEZONE`. The prompt already tells the agent the
person's time; a container left on UTC made `date`, file timestamps and anything
scheduled from the shell disagree with it by the person's offset. One resolution
for prompt and container is what keeps them from disagreeing again. A deployment
that sets nothing sees what it saw before: no saved zone and `TIMEZONE=UTC` give
UTC.
