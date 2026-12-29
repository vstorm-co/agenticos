# Sandbox dev-server previews

Status: the AgenticOS side (phases 2 to 4) is implemented for #3184 and was
checked end to end on 2026-12-18 against a stand-in sandboxd that serves the
routes in section 2. The sandboxd routes (phase 1) are not released yet; until
they are, `open_preview` reports previews as unsupported. Verified against
AgenticOS `main` at `d67654d2d0` (1.127.0) and pydantic-ai-backend `origin/main`
at `ce776cf` (0.3.0).

## The problem

An agent can already write a multi-file app in its sandbox and run `npm run dev`.
The person cannot see the result. Three things stop it:

- Nothing exposes a sandbox session port. sandboxd starts each session container
  with `sleep infinity` and no published ports
  (`pydantic_ai_backends/backends/docker/sandbox.py:378`), and AgenticOS has no
  preview route, table or setting.
- The Browser tab cannot open it. The managed browser refuses private, loopback
  and link-local addresses (`backend/app/agents/capabilities/browser_use/_endpoint.py:176`),
  and it runs on its own Docker network anyway.
- Visuals render one self-contained HTML page through the artifact pipeline. They
  have no build step, routing, multiple files or HMR.

The `desktop` runtime is the only workaround today: start the server there and
look at it through Firefox on the remote screen. It is a picture of an app, not
an app.

## What exists to build on

| Need | Existing piece |
| --- | --- |
| Workspace tab | `WorkspacePanel` in `frontend/src/components/chat/chat-workspace-context.tsx:22`, tabs enabled from capabilities in `chat-container.tsx:304-310` |
| Isolated content origin | `ARTIFACT_ORIGIN` (`backend/app/core/config.py:302`), CSP in `services/artifact.py:573-624`, frame allowlist in `frontend/src/lib/csp.ts:54` |
| Authority for a session | `SandboxWorkspaceService.recorded_for_task` / `open_recorded` (`services/sandbox_workspace.py:757-859`): conversation for write, workspace row for the session, `scope == "conversation"`, matching conversation |
| Socket authority with rechecks | `services/conversation_environment_stream.py:141-189`: refuses API keys, re-reads membership and the environment periodically and before commands |
| Relay into a container | `pydantic_ai_backends/backends/docker/_browser_bridge.py`: a fixed helper run through Docker exec that connects to `127.0.0.1:9222` inside the container |
| Session credential | `SandboxdWorkspace.session_access()` (`workspaces/_sandboxd.py:393`): the session's scoped token, only from a workspace this process has opened. Not used by previews: see "Which credential the relay sends" |
| Older sandboxd detection | `services/sandboxd_compat.py:93-140` |

What does not exist: an HTTP reverse proxy anywhere in the API (today's relays
stream JPEG frames or CDP text over WebSockets), and wildcard host routing in
Traefik or nginx.

## Proposed design

### 1. First runtime: local Docker sandboxd, `workbench` only

sandboxd and a `workbench` container sit on different Docker networks
(`docker-compose-dev.yml:283-319`), so sandboxd cannot open a TCP connection to
the container. It can always run an exec through the Docker socket it already
holds. The relay therefore copies the browser bridge pattern: a fixed helper
inside the container connects to `127.0.0.1:<registered port>` and nothing else.

Consequences:

- No port is published and no network changes. The dev server binds to
  `127.0.0.1`, so bridge peers cannot reach it.
- The relay can never become a general proxy: no type in the contract carries a
  host, URL or container identifier.
- Daytona, E2B, OpenSandbox and the person's own computer report "unsupported".
  Each has a native preview URL with different token scope, WebSocket and
  revocation guarantees; each needs its own review before it is added.
  Provider preview URLs and tokens are never sent to the browser.

### 2. The sandboxd contract (upstream, pydantic-ai-backend)

New routes under `/sessions/{session_id}/previews`, authenticated with the
connection's `X-Sandbox-Token`, as every other sandboxd call AgenticOS makes:

| Route | Behaviour |
| --- | --- |
| `POST /` | Register `{port}`. Returns an opaque id and the state |
| `GET /`, `GET /{id}` | List, or inspect with a bounded readiness probe |
| `/{id}/http/{path}` | Stream one HTTP request and response, query preserved |
| WS `/{id}/ws/{path}` | Relay one WebSocket, subprotocols preserved (`vite-hmr`) |
| `DELETE /{id}` | Revoke and close every open relay |

States: `starting`, `ready`, `stopped`, `expired`, `error`, each with a reason.
The library exposes the same thing as a typed `SupportsPreviews` protocol and a
capability descriptor (`supported`, `reason`, allowed ports, limits); a service
without the descriptor reports unsupported.

sandboxd enforces:

- Operator opt-in, `workbench` only, one registration per session, a small port
  allowlist (for example 3000, 5173, 8000).
- A registration is bound to the session's container id. A preview request uses
  `peek()` (`remote/server.py:1724`), never `sandbox()` (`:1656`), so it can never
  wake, heal or recreate a session. Hibernation, replacement, expiry, deletion and
  a sandboxd restart end the registration.
- Readiness separates "connection refused" from an HTTP error: a 404 from a
  listening server is ready.
- The relay connects from inside the session container's network namespace,
  so a server listening on `127.0.0.1` is reachable, not only one on `0.0.0.0`.
  The `open_preview` tool tells the agent either address works.
- Limits on concurrent connections, header and body size, buffering, socket
  lifetime. Preview traffic does not extend the session's idle deadline.

This ships as a new library and sandboxd release before any AgenticOS change,
and AgenticOS raises its floor in the same PR that uses it.

### 3. AgenticOS: opt-in at two levels

- Deployment: `SANDBOX_PREVIEW_BASE_URL`, unset by default. Setting it switches
  the feature on and names the preview site in one value (see the implementation
  contract below).
- Agent: `SandboxConfig.dev_server_preview: bool = False`
  (`agents/capabilities/sandbox/__init__.py:79`). A new optional field with a
  `False` default, so stored specs load unchanged; the `agent-spec` skill decides
  whether `SPEC_VERSION` moves. Publish refuses `True` when the setting is unset
  or the binding's backend is not `service`.

Existing agents are never switched on.

### 4. AgenticOS: the agent tool

One tool, added to the sandbox toolset only when the binding opts in:
`open_preview(port, path="/", title)`. It registers the port through sandboxd,
waits a bounded time for `ready`, records the preview and returns its state and
the last lines of the server's output on failure. The person sees the tab open.
The agent learns nothing about the person's interaction with the app; live
inspection is out of scope (see open questions).

The agent starts the server itself through `execute`. `/run` waits for the
command to finish (`remote/server.py:3018-3038`), so the runtime briefing must
tell the agent to start it detached with output redirected to a file. The
spike (phase 0) checks that this is reliable; if it is not, sandboxd needs a
supervised background process API first.

### 5. AgenticOS: the preview origin and proxy

Each preview gets its own host: `<preview id>.<preview site host>`. A path
prefix on one origin does not work: Vite and most frameworks emit root-relative
imports and expect the HMR socket at the origin root, and two previews on one
origin would share storage and cookies.

The preview site must be a registrable domain separate from the console and
from `ARTIFACT_ORIGIN`, for the same reason `ARTIFACT_ORIGIN` is. It needs
wildcard DNS and a wildcard TLS certificate (DNS-01 challenge). That is a real
deployment cost and is the main reason the feature is off by default.

Access:

1. The console asks the API for a short-lived signed token for one preview
   (same mechanism as `create_artifact_view_token`, `core/security.py:322`).
2. The iframe loads `https://<id>.<domain>/__agenticos/enter?token=...`. The API
   checks the token, sets a host-only `__Host-` cookie for that preview host
   (`Secure`, `SameSite=None`, `Partitioned`) and redirects to the requested
   path.
3. Every later request and WebSocket upgrade on that host carries only that
   cookie. The console's session cookie never reaches the preview domain.

The API serves the preview host from the same process, dispatched on `Host`
before the normal router. For each request it checks: the setting, preview row
not closed or expired, cookie matches the preview, the person is still a member
whose sign-in session is live (and second factor, where the deployment requires
one), the person still has write access to the conversation in that
organization, and the workspace row still matches. The agent binding is not
rechecked: turning the option off stops new previews, and open ones end within
their lifetime. Vite fetches hundreds of modules on
first load, so a positive check is cached per preview for a few seconds;
WebSockets are rechecked on the same interval as
`conversation_environment_stream.py` and closed on refusal.

The proxy strips its own cookie from `Cookie`, `Authorization` and every
`X-Sandbox-*` header before forwarding, drops `Set-Cookie` with a `Domain` attribute from responses, refuses
redirects to other hosts, and sets its own CSP `frame-ancestors` to the console.
Previews share a site, so the cookie goes with a request from another preview's
page too, and a `<script src>` sends no `Origin`. Each response carries
`Cross-Origin-Resource-Policy: same-origin` in place of the app's own, and a
request whose `Sec-Fetch-Site` names another origin is refused unless it is a
navigation, which the console's frame is.
The iframe uses `allow-scripts allow-same-origin allow-forms allow-modals`:
`allow-same-origin` is safe here only because the origin is unique to one
preview and outside the console's site.

A new table, `sandbox_previews`: id, organization, conversation, workspace,
created-by user, sandboxd registration id, port, path, title, state, reason,
created, expires, closed. At most one preview per workspace is open, held by a
partial unique index; opening another closes the previous one. The proxy reads
authority from it, never from the host name alone.

### 6. AgenticOS: the workspace tab

A new `preview` value in `WorkspacePanel`, enabled when the agent's sandbox
binding opts in. It is a separate tab, not part of Browser: Browser draws
screencast frames of a remote browser, a preview is a live iframe. Both sit in
the same workspace rail, so this is not a second side panel.

The tab shows the title, state (starting, ready, stopped, expired, error),
refresh, open in a new tab, and the server output on failure, with a restart
action that asks the agent. The iframe stays mounted while the person switches
to Visuals, Browser or Files, so the app does not reload. On phone the tab
behaves like the other workspace tabs. All copy goes through next-intl.

"Open in a new tab" is the fallback where the browser blocks the partitioned
cookie in an iframe (see open questions); there the preview host is first-party.

## Implementation contract (AgenticOS)

Settled on 2026-12-18 for the first AgenticOS implementation, which is built and
tested against the sandboxd routes above before sandboxd ships them. Until it
does, sandboxd answers 404 on them and `open_preview` tells the agent previews are
unsupported on this sandbox service.

**Setting.** One setting instead of a flag and a domain:
`SANDBOX_PREVIEW_BASE_URL` (for example `https://preview.example.net`, or
`http://preview.localhost:8000` in development). Unset means the feature is off.
A preview's origin is `<scheme>://<preview id as 32 hex>.<host>[:port]`. The
frontend reads the same variable for `frame-src`
(`<scheme>://*.<host>[:port]`).

**Spec.** `SandboxConfig.dev_server_preview: bool = False`, titled "Live app
previews". Publish refuses it unless `backend` is `service`. At run time the
tool is offered only when the setting is set and the run's workspace is a
`service` workspace scoped to the web chat conversation.

**Tool result.** `open_preview` returns JSON:
`{"sandbox_preview": {"id", "title", "state", "reason", "port", "path"}, "message"}`.
The console draws it as a card that opens the Preview tab on that preview.

**REST, under `/api/v1/conversations/{conversation_id}/sandbox-previews`.**
Access is the conversation's write access; anything else is 404.

| Route | Answer |
| --- | --- |
| `GET ""` | `{items: SandboxPreviewRead[], total}`, newest first |
| `GET /{preview_id}/entry` | `{url, expires_at}`: a one-minute entry address for an iframe or a new tab |
| `DELETE /{preview_id}` | 204. Closes the preview here and in sandboxd |

`SandboxPreviewRead`: `id`, `conversation_id`, `title`, `port`, `path`,
`state` (`starting`, `ready`, `stopped`, `expired`, `error`, `closed`),
`reason` (text or null), `created_at`, `updated_at`, `expires_at`.

**Preview host.** `GET /__agenticos/enter?token=` sets the preview cookie and
redirects to the preview's path. Every other path and WebSocket upgrade on the
host is the app. A refused or expired request answers a small HTML page saying
to reopen the preview from the chat; a refused WebSocket closes with 4403.

**Who.** A signed-in person only: API keys, key-scoped sessions and the
publisher fallback are refused, so an impersonation session cannot open or
reach a preview. The person needs write and turn access to the conversation.

**sandboxd relay.** AgenticOS forwards to `/{id}/http/{path}` and
`/{id}/ws/{path}` with the connection's `X-Sandbox-Token`. sandboxd must:

- mark every answer it makes itself (unknown, stopped or expired registration,
  limit reached) with `X-Sandbox-Preview-Error: <state>`, so the proxy can tell
  sandboxd's refusal from the app's own 404 or 502 and never shows the former
  as the app;
- send the dev server `Host: localhost:<port>`, so a dev server's host check
  accepts the request without the agent configuring it (open question 3);
- answer `404` or `405` on the routes while it does not support previews, which
  AgenticOS reports as unsupported.

**Which credential the relay sends.** The connection's token, not the
session-scoped one from `session_access()`. A relayed request arrives from the
browser with no run behind it, and `session_access()` returns a token only for a
workspace this process has opened; opening one to get it could attach or wake
the session, which a preview must never do. The token's reach is kept to one
registration by AgenticOS instead: the row's organization, conversation and
workspace decide the session and registration ids, the finished upstream
address must still be under `/sessions/{session}/previews/{id}/http/` or
`/ws/` (`PreviewUpstream.within`), browser `X-Sandbox-*` headers are dropped,
and redirects are refused so the token cannot follow one. The token never
reaches the browser or the dev server. If sandboxd later stores a session token
AgenticOS can read without opening the session, the relay can move to it.

## Delivery

| Phase | Where | Content |
| --- | --- | --- |
| 0. Spike | local only | Vite app in `workbench`, detached start, exec relay of HTTP and HMR through Compose, measured with a cold load of a real React app |
| 1. Runtime | pydantic-ai-backend | Contract, Docker relay, capability descriptor, lifecycle and limit tests, release, new sandboxd image |
| 2. Backend | AgenticOS | Settings, spec field, tool, table and migration, token and proxy, authority checks, compat detection |
| 3. Console | AgenticOS | Preview tab, CSP `frame-src`, onboarding note, translations |
| 4. Docs | AgenticOS | `docs/sandbox.md`, `docs/configuration.md`, `docs/reference/capabilities.md`, deploy notes for the wildcard domain, all four languages |

Phases 2 to 4 shipped first, in one AgenticOS PR, and degrade to "unsupported"
until phase 1 is released. Phase 1 then needs no AgenticOS change beyond the
pinned sandboxd version.

## Acceptance before it is switched on anywhere

- With the setting unset, Visuals, Browser and Files behave as before.
- A real Vite edit reaches the open preview through HMR, including a new route
  and a new asset.
- Startup failure, port not ready, stopped process, expired session and revoked
  access each show their state and a recovery action.
- A preview is refused to another organization, another conversation, a member
  who lost write access, a revoked preview and an expired session. A preview
  request never wakes a hibernated session.
- No console cookie, API token or sandbox token reaches the preview host or the
  dev server.

## Open questions

1. **Third-party cookies in the iframe.** Chromium supports `Partitioned`
   cookies and Firefox partitions third-party cookies by default. Safari needs
   testing; if it fails, Safari users get
   "open in a new tab" only. An alternative is a service worker on the preview
   host that attaches the token, at the cost of complexity.
2. **Exec per request.** One Docker exec per asset may be too slow for Vite's
   module graph. The spike measures it; the fallback is one long-lived,
   multiplexed helper per registration.
3. **Vite host checks.** Patched Vite releases (6.0.9, 5.4.12, 4.5.6 and later)
   refuse an unknown `Host` header unless it is in `server.allowedHosts`, and the HMR client must use port 443
   (`server.hmr.clientPort`). Either the proxy rewrites `Host` to `localhost` and
   the briefing sets the client port, or the briefing tells the agent the
   preview host. Rewriting is simpler and keeps the agent out of it. Settled in
   the implementation contract: sandboxd's relay sends `Host: localhost:<port>`;
   the client port is checked in the spike.
4. **Live inspection.** Should the agent be able to see the running app?
   Not in v1; `preview_visual` checks a fresh render, not a live server, and the
   browser's private-address refusal stays.
5. **Lifetime.** A maximum preview lifetime independent of activity (proposal:
   the session's idle deadline, with no extension from preview traffic).
6. **Who may open it.** The proposal limits a preview to people with write
   access to the conversation. Shared read-only viewers of a chat would not see
   it.
