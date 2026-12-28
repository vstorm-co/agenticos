# Security

This page is what a HIPAA- or SOC 2-shaped security review hands over: the trust
boundaries, what data leaves the deployment and to whom, what is encrypted where,
and a controls matrix that names — for each control — the mechanism in this
codebase that satisfies it and the test that holds it true.

It describes what **is**, not what would be nice. A row with no mechanism says so,
and links the issue that would build it. For how to report a vulnerability and the
production hardening checklist, see [`SECURITY.md`](https://github.com/vstorm-co/agenticos/blob/main/SECURITY.md)
at the repository root; this page is everything else, in one copy.

Two neighbouring pages answer the questions a review asks next and are not
repeated here: [Data protection](data-protection.md) for where personal data
lives, what a deletion actually reaches and which gaps are still open, and
[Licences](licenses.md) for every third-party component the images ship.

## Threat model

The platform is self-hosted and multi-tenant. The design assumption is that the
operator's infrastructure is trusted and every request into it is not, so the
boundaries that matter are the ones a request crosses on its way to the data.

| Boundary | What crosses it | Trusted on the far side? |
|---|---|---|
| Browser → BFF (the Next.js route handlers) | A session cookie, the organization header, form input | No — but the BFF does not verify the cookie: it reads the `httpOnly` `agenticos_access_token` and forwards it as a bearer header (`frontend/src/lib/platform-proxy.ts`). It is a credential-forwarding boundary; verification is the API's job |
| BFF → API (FastAPI) | A JWT bound to a DB session, the `X-Organization-Id` header | No — the token is verified per request, the session is checked for revocation, and the org is resolved from the token |
| API → PostgreSQL / Redis | Queries and cache reads, over TLS when configured | Yes — the store is the operator's; what it protects at rest is under "What is encrypted where" |
| API / worker → model providers, channels, MCP servers, search vendors, Logfire | Prompts, tool calls, queries, replies, traces | No — these are third parties; what reaches them is a per-agent decision, except deployment-wide tracing (below) |
| Browser ↔ realtime provider (a [voice call](voice.md) over WebRTC) | The caller's microphone audio and the agent's spoken answer | No — the browser holds no provider credential: the server answers its SDP offer, an offer opening a data channel is refused, and no client secret is ever minted. Tools, approvals and transcripts run on the server's sideband |
| Worker → connectors (Google Drive, S3, …) | Credentials unsealed from the vault, fetched documents | No — a connector credential is a vault secret referenced by id |
| A visual or an app → the console | A request to open a link, or to send a follow-up message as the person | No — the page is model-written script that may have read hostile input. A link opens and a follow-up is sent only after a person reads it and clicks, in the console's own DOM; a follow-up with no user interaction behind it is dropped |
| A room's members → an agent one of them asked ([rooms](#rooms)) | Their messages in the room, read by the model as context | No — another member's words are quoted under their name, never taken as instructions; the run acts with the authority of the person who asked |
| Worker → public websites (the `web` connector) | GET requests for pages, sitemaps and robots.txt; no credential | No — the start URL is typed by a tenant and every link after it is chosen by the site, so each request and redirect is SSRF-checked and dialled at the checked address (`app/core/pinned_http.py`), and stays on one host. A start URL on a host the operator listed in `OUTBOUND_PRIVATE_ALLOWLIST` may reach that listed host; a public start URL never can |

Authority inside a tenant is never a role name on a route: it is a membership row
plus the permission catalog (`app/core/permissions.py`), resolved per resource.
Two callers who share a role can reach different rows, because a grant on one
resource widens what a role allows without promoting the member.

A WhatsApp bot can answer anyone who messages its [public line](channels.md#whatsapp-public-line). The stranger runs as the agent with its published grants and explicitly bound organization connections. It cannot use personal accounts, platform MCP table operations or page publishing.

Opening, binding, changing the environment or resuming the line requires a spending ceiling. Customers receive a neutral refusal without configuration details. Review every enabled native capability and organization MCP tool before opening the line.

Only public-line customers may have their phone number retained; full numbers require `channels:manage` and are excluded from request traces. See [Data protection](data-protection.md#whatsapp-customers).


## What leaves the deployment

Apart from [deployment diagnostics](configuration.md#diagnostics), which are on by
default, every outbound call is one the deployment configured, and each is a
boundary a client's review will ask about.

| To | What | When |
|---|---|---|
| The configured model provider | The prompt, the model's output, tool arguments and results | Every run — unless the model runs on the operator's own infrastructure, in which case nothing leaves |
| The configured channel (Slack, Teams, Telegram, Mattermost, Discord, WhatsApp, Feishu / Lark) | The agent's generated replies — text, images and attachments; WhatsApp's go to `graph.facebook.com`, a Feishu or Lark bot's to `open.feishu.cn` or `open.larksuite.com` according to its edition, and AgenticOS stores only a sender's business-scoped id, profile name and masked number, never a message id or phone number in a log | Whenever an agent is exposed through that channel; each `send_message` posts to the provider (`app/services/channels/`) |
| Logfire | Traces, which carry prompts and outputs unless the agent says otherwise | Two independent paths. A per-agent observability token traces that agent, and its `content` mode decides how much the span carries - `none` reduces it to timing, tokens, cost and tool names (#1413). A deployment-wide `LOGFIRE_TOKEN` instruments **every** run, in the API and in the worker alike (`app/core/logfire_setup.py`), so with it set, the content of any agent that did not ask for `none` leaves; an agent that did is pinned to content-free instrumentation on that tracer too (`suppress_content`), so the mode holds on both paths, and a specialist of that agent inherits it, written inline or invented mid-run. One gap it does not cover: an attach that fails, which is logged and left. Neither path is on by default. There is deliberately no filtered middle ground - a partly-scrubbed export is a guarantee nobody can audit ([#1616](https://github.com/vstorm-co/agenticos/issues/1616)) |
| MCP servers | Tool calls and their arguments | Only for the tools an agent is bound to |
| A web-search vendor (Tavily, DuckDuckGo) | The search query | Only when the search capability is granted |
| An embedding provider | Document text, at ingestion | Only for a knowledge base whose provider is remote |
| The map tile server `VISUAL_MAP_TILES` names | From this deployment, never from a page: the coordinates of each tile a map shows that is not already cached | Only when the setting is on and someone opens a map. A page sends the deployment three numbers, each checked against its zoom; the server's address and key stay on the server ([Apps](artifacts.md#how-the-page-is-isolated)) |
| A realtime voice provider (OpenAI, Azure OpenAI, Google, xAI) | During a [voice call](voice.md): the caller's audio, the agent's instructions, tool definitions and results, and the conversation's earlier turns as text when a call starts or reconnects | Only for an agent whose Voice section names that provider, while a call is open. No audio is stored here; what the provider keeps is governed by your agreement with it |
| A speech-to-text provider | A recording: a channel voice note, a dictation in `/chat`, or a visitor's on a hosted page or widget set to `server` | Whenever one is transcribed. A visitor's dictation is anonymous and outside every model budget, so what bounds it is the link's rate limit times the longest dictation. By default a dictation is raw PCM whose samples are counted and refused over the limit before it is sent, so that bound is exact; a deployment that [accepts compressed audio](deployment.md#what-a-dictation-may-be-uploaded-as) reads the length from the file's header instead, which a hand-built file can understate - [channels](channels.md#dictation-on-a-widget-or-a-hosted-page) works through the worst case either way. On `browser`, the visitor's browser sends the audio to its own vendor instead, and nothing passes through here |
| The diagnostics collector | The version, database and worker health, coarse usage counts, counts of failed runs, jobs and ingestions by closed category, and a pseudonymous activity signal; never prompts, conversations, file names, account names, email addresses, provider keys or exception messages | Hourly from the worker and, from each browser or app, while someone is active; off with `DIAGNOSTICS_ENABLED=false`, or sent to a collector you run with `DIAGNOSTICS_COLLECTOR_URL` ([configuration](configuration.md#diagnostics)) |

## What is encrypted where

There is one application-level encryption mechanism, and it is deliberately the
only one: the vault (`app/core/vault.py`). Except for the native subscription store below, every **connector and API credential**
at rest is sealed in a per-owner envelope whose wrapping key is derived, through
HKDF, from the organization (or user) it belongs to — so a ciphertext copied into
another organization's row fails to unwrap. The master key is rotatable without
re-encrypting the payloads.

CLIProxyAPI subscription accounts are a maintainer-approved exception to the Vault rule. The native store on `subscription_accounts` keeps provider tokens, account state, refresh journals, `keys.json` and `config.yaml`. The binary owns sign-in, refresh and recovery; saving to Vault only at shutdown could lose rotated tokens or refresh receipts after a crash. A full Vault adapter must cover all persistent mutations and the journal before replacing this store.

Directories use `0700` and configuration/key files `0600`; processes are isolated per organization, person and membership generation and bind to loopback. These controls do not encrypt the volume or backups, cryptographically bind files to an owner, or participate in Vault key rotation. Protect the entire volume as credentials and encrypt its storage/backups where required. Other model keys and connector credentials continue using Vault. [Vault](secrets.md#native-subscription-store).

Not everything the platform stores is a vaulted credential, and this is stated
plainly because a review will find it:

- **Short-lived bearer tokens** — organization invitations
  (`OrganizationInvitation.token`), channel-link requests
  (`ChannelLinkRequest.token`) and conversation share links
  (`ConversationShare.share_token`) — are random `String(64)` columns looked up by
  equality, not vault-sealed. Whoever holds the value can use it, so they are
  protected by expiry and single use rather than encryption. Session refresh
  tokens are the exception that is hashed at rest (`sessions.refresh_token_hash`).
- **Embedding test tokens** - the proof that a Test passed, which a save presents - are signed
  JWTs (HS256 with `SECRET_KEY`), valid for 10 minutes and bound to the exact values tested. They are
  not credentials: access-token authentication refuses any token whose type is not `access`, so one
  cannot sign anybody in. A connection row holds the id of a Vault secret, never its value, and the
  audit entries for a connection or an embedding change hold no key, token or URL query string.

- **Uploaded and chat files** sit wherever `FILE_STORAGE_BACKEND` puts them
  (`app/services/file_storage.py`). On `local`, the default, that is the API
  container's filesystem in the clear, protected only by volume encryption. On
  `s3` they are objects in a bucket the deployment names, and
  `FILE_STORAGE_S3_ENCRYPTION` decides what each write asks for: `sse-s3`, the
  default, or `sse-kms` under a key the client controls — or `none`, which sends
  no encryption header at all and exists for an S3-compatible store with no KMS
  behind it. On `none` the objects are as encrypted as that store makes them and
  no more. `agenticos cmd doctor` prints which backend a running deployment is
  in.
- **Message bodies, `rag_documents` and their vectors, and sandbox workspaces**
  are stored as plaintext columns, pgvector rows and workspace files. The vault
  seals credentials, not content; at-rest protection for these is disk-level.

The S3 backend is a deployment-time choice and does not migrate what the local
one already holds; [configuration](configuration.md#uploaded-files-at-rest) has
the settings and [file processing](file-processing.md#storage) the reasoning.

## What is held about one person, and what happens to it

GDPR art. 15 asks what you hold about somebody and art. 17 asks you to remove it.
Both are answered from this table, on purpose: an inventory that lists a table
for the export and forgets it for the deletion is worse than none, because it
reads as complete.

The line it draws is **about** versus **created by**. What is about a person goes
with them; what they created on the organization's behalf — an agent the team
runs on, a knowledge base, a stored credential — is handed on, because deleting a
colleague's account must not delete the agent the team depends on.

| Table | On deletion | In the export | Why |
|---|---|---|---|
| `users` | Deleted | Profile, without the password hash | The account itself |
| `conversations`, `messages`, `tool_calls` | Cascade, except a project's chats, which stay with the team | Threads they started, every turn in them; in a project's chat, wherever they typed, only their turns and the answers to them | Theirs, and a transcript with every second turn removed answers nothing. A project's chat is several people's, and the other members' turns are theirs |
| `chat_files` | Cascade; the bytes are unlinked after the commit | Not listed | The row cascades from the message and the file on disk does not, so the paths are collected before the delete and unlinked after it commits - otherwise the bytes outlive the request that asked for them to go, reachable by nothing and deleted by nobody. The transcript in the export names the attachment; the bytes are downloadable while the account exists, not packaged into it |
| `message_ratings` | Cascade | Yes | An opinion they expressed |
| `sessions` | Cascade | Device, address and times — never the credential, which is a hash | Where they signed in |
| `browser_profiles` | Parent references become `NULL`; a retryable receipt remains until the encrypted remote profile is purged | No encryption key or browser authentication state | Private keys are bound to the original person and logical scope; owner deletion never transfers them to a team |
| `api_keys`, `oauth_grants` | Cascade, with the codes and tokens a consent was exchanged for | Keys they issued and clients they let act as them: name, prefix, permissions and dates — never a key, a hash or a token | A credential acting as them is theirs to see; the platform's own per-run assistant keys are not listed |
| `conversation_favourites`, `dashboard_layouts`, `dashboard_presets`, `user_slash_commands` | Cascade | Layouts and shortcuts | Personal settings, meaningless to anybody else |
| `user_statuses` | Cascade | Yes | A status they set about themselves |
| `agent_memory_files` (`owner_key = person:<id>`) | **Purged explicitly**, under a lock a concurrent write takes too | Yes | A string key with no foreign key: nothing cascaded, so every note survived the account — and a run writing one mid-deletion would have recreated it |
| `agent_workspaces` (`scope = user`) | **Purged explicitly** | No | `owner_ref` is a string for the same reason `owner_key` is, so no cascade follows it, and a state-backed workspace holds the files themselves |
| `organization_members` | Cascade | Which organizations, as what, since when | A row naming them directly, already visible to an administrator |
| `channel_identities` | **Purged explicitly** | Yes | `SET NULL` left the row holding a Slack id, a username and a display name about somebody who is gone, linked to nobody |
| `oidc_usernames` | `SET NULL` — the username is retained, naming no account | The username the account holds | A homeserver keeps `@ada` with whoever registered as `ada`, so a name freed by a deletion would link the next account the provider calls `ada` to that Matrix account. Recorded only while `MATRIX_OIDC_HOMESERVERS` is set |
| `agent_runs` | `SET NULL` — retained | Runs they started, and what each cost | Spend is the organization's record; an anonymous run still counts against the month |
| `agents`, `knowledge_bases`, `skills`, `contexts`, `agent_triggers`, `agent_environments`, `agent_exposures`, `service_connections` | `SET NULL` — retained | No | Created *for the organization*. Removing them would take the team's work with the person |
| `organization_secrets` | `SET NULL`, with a private secret promoted to the organization | No | A credential the organization runs on. The promotion is what keeps an ownerless private secret from blocking the deletion |
| `organizations` | Personal org deleted; a shared one they created is reassigned to another owner | No | Nobody may be left with an organization that has no owner |
| `resource_grants` | Cascade on the grantee; `SET NULL` on the granter | No | A grant *to* them is theirs; a grant they *made* is the organization's record of who may do what |
| `app_admin_audit_logs` | **Retained**, actor id kept | **No** | The organization's record of what was done in it. An entry naming a deleted account is honest; one with its actor removed is worse than useless, and it is not the person's to take away |
| `embed_visitors` | Untouched | No | A visitor is a browser key, never an account — there is nothing here about a person with a login |

!!! warning "What erasure does not reach, and the docs say so rather than the deployment finding out"

    **Memories in a removed mem0 integration.** A deployment that used mem0 (removed in #2090) may retain those memories in the external service. The upgrade now refuses while legacy bindings remain, preserving endpoint and credential mappings until an operator verifies external erasure and explicitly removes the bindings. It neither deletes vault credentials nor erases/imports remote data. Forgetting a person or clearing an agent here no longer reaches that service. Review unused vault keys, revoke retired provider credentials and handle the external memories separately. See the [upgrade checklist](deploy.md#native-memory-upgrade).

    **Identity provider usernames.** A deleted person's provider username stays
    in `oidc_usernames`, naming no account, so that it never links somebody else
    to their Matrix account. It is recorded only while `MATRIX_OIDC_HOMESERVERS`
    is set, and kept after it is cleared.

    **Backups.** A deletion removes rows from the live database. Whatever backup
    schedule a deployment runs keeps them until it rolls over, and no
    application-level erasure changes that.

    **A model provider's own retention.** What was sent to answer a turn is
    subject to the provider's policy, which [models](models.md) covers and this
    deployment does not control.

### Self-service, and what an administrator adds

A person does not need an administrator for the ordinary cases.
`GET /me/data/export` is the whole table above in one JSON document, rate-limited
per hour and recorded in the audit trail — including when somebody exports
themselves, because an export is the shape of a breach when the caller is not who
they claim to be.

The document is assembled and serialized whole, so it is bounded:
`PERSONAL_DATA_EXPORT_MAX_CHARS` (16 million characters by default) is how much
conversation text one document may carry, and an account holding more is refused
with both numbers rather than answered with a silently partial document. Producing
that one is the operator's job, from the database. `DELETE /conversations/{id}` removes one thread, its turns and
the files that arrived with it, checked against the caller's own ownership
(FA-015).

An administrator adds two things and both are audited:
`GET /admin/users/{id}/export`, which **requires a reason** — reading a
colleague's entire conversation history is legitimate about twice a year and
serious every time — and `DELETE /admin/users/{id}`, where a reason is optional
because an offboarding usually has nothing to explain.

## A page's data and its address { #a-pages-data-and-its-address }

A [published page](artifacts.md#live-data) can read table data. That is the one
place where a member's data reaches other members by an agent's work, so the
controls are listed here rather than only as matrix rows.

**The delegated read.** Every viewer of a bound page reads the same records, through
the page's frozen page queries, **with the page owner's access**. That is a
deliberate delegation of the owner's table access to the page's audience. Its
controls:

- The data is shared only by the owner's [consent](artifacts.md#consent-the-owner-decides-who-reads-the-data),
  made per version, after reading the queries in words and every linked table they
  reach, and bound to the owner's membership and to a fingerprint of what was shown.
  A republish that reads anything different waits for it. Any editor may withdraw it,
  which also lowers every `edit_data` grant on the page to `edit`.
- The owner is rechecked on every serve: an active member, with `read` on every table
  the queries reach. An owner who loses access, or leaves, darkens the page's data.
- A query is resolved to ids at publish and compared on every load with the tables as
  they are: a column whose meaning changed or that was archived, an archived table, or a
  linked table labelled by another column, serves nothing until the page is published again.
- Widening who opens such a page is the owner's, or an Owner's or Admin's for them; an
  editor, or an agent through `share_artifact`, can only file a request. Admins are trusted
  and act directly; the controls are aimed at agents, impersonation and outsiders.
- Auto-consent and `edit_data` are the two standing consents. Auto-consent is turned on only
  by the owner, as themselves. `edit_data` is granted by the owner or an Owner or Admin, as
  themselves. Both follow a popup whose text is recorded in the audit entry.

**The content address.** A member's page loads from `/artifact-content/<token>`. The
token is signed, names one version and carries an audience, `member` or `public`; the
route accepts both. Every content response's `frame-ancestors` includes the console, because the
console frames the page for a member and for a public link's own page (`/a/<key>`), which
lives there. The embed document's origin and a link's listed embed sites are added only for an embeddable page: one with a
public link and no password. Only a `member` token can carry data. When the console asks
for data on load, that token also says so, and the route reads the bindings for the viewer
it names, as they are served now: the member is looked up again, must still be allowed the
page, and gets data only for the version they are served. Thumbnails, cards and history
versions get none. A `public` token can carry data too, under [the gates below](#public-data);
it is never trusted past the link it names.

### The public address { #public-data }

A public token carries `pk`, a hash of the link's
key, which the content route must find to be the link's current key on every load: a replaced
or removed key is a 404 whatever the token's remaining lifetime. It carries `pw`, a digest of the
link's password hash (none without a password), and `inj`, true only when the page's data gate
held when it was minted.

Data is written into the page only while the key, the password
state, the expiry, the served version, the organization's `public_live_data` switch, the page's public
data consent, the members' consent and the owner all hold, checked afresh on every load before
any read or any cache. A failing load renders every binding `unavailable` with no reason. The
public wrapper and the embed never ask for data and have no refresh. See
[live data on a public link](artifacts.md#live-data-on-a-public-link).

**The URL is a bearer credential.** For its lifetime - five minutes by default
(`ARTIFACT_VIEW_TTL_SECONDS`), at most ten loads a minute per address - anyone who
holds the address of a member's page that was minted for data loads it with that
viewer's injected records, from anywhere, and the response is never cached. It is
therefore kept out of logs and the rate limit counts it by its digest. Do not paste
such an address into a ticket or a chat. A public address's records are the ones its link
may show now, and it stops carrying any when its key is replaced, its password changes or the
consent is withdrawn.

**Not an action.** `share_artifact` shares nothing. It files a request for the owner,
who answers in the console, signed in as themselves; so a page that has been talked
into asking cannot widen itself.

**Not logged.** A record's values never reach logs, traces or audit entries: the audit
trail holds the fingerprint, the version, who consented and what text they confirmed,
never a row or a filter value.

## A page that starts workflows { #a-page-that-starts-workflows }

A page's script is untrusted: it is written by a model that may have read something
hostile. [Actions](artifacts.md#actions) let it ask for a workflow to run, so what it
can do is bounded by controls the page cannot change:

- **An allowlist the publisher reviewed.** A page declares at most five workflows, each
  bound in the agent's Workflows capability, live, started by hand and runnable by the
  person behind the publishing run. A run with nobody behind it cannot declare or change
  them. A restore checks them again.
- **An agent is one the person could run.** An action may instead name one of the
  publishing agent's subagents. It runs as the viewer, with their permissions, approvals
  and budget, in a conversation that is theirs; its questions are answered in the
  console, and the files it presented open under the viewer's own access. See
  [an agent as an action](artifacts.md#agent-actions).
- **The page's wording decides nothing.** The label is plain text without hidden
  characters; the console titles its dialog with the workflow's own name and quotes the
  label.
- **A person confirms every run.** The dialog shows every input value as text, with
  invisible characters written out; Run is disabled for half a second and never focused;
  one question is open at a time, and three declines stop the questions until the page
  is reopened.
- **The request is checked twice.** The console accepts a message only from the page's own
  frame under that load's nonce, and only for an action the server listed for this viewer
  and the served version; it checks the input against the workflow's fields before it
  asks. The start route repeats the checks: the version must be the one served, the
  workflow declared and runnable by the caller now, the session not impersonated.
- **Only the page viewer can ask.** The address carries an `acts` claim, set only for the
  console's viewer. Public links, embeds, previews and thumbnails reject the call and
  carry no actions.
- **The run is the person's.** Their permissions, budget and rate limit (10 runs a minute
  by default), recorded with the `app` trigger and audited without its input.
- **The page learns little.** A run's status, answer text, structured answer without file
  references and the first line of an error, at most 200 characters, only for a run
  that page started for that person.

### A public page and its form { #a-public-page-and-its-form }

On a public link or in an embed nobody can confirm a run, so a page there gets no actions.
It may still send values to one [Form trigger](artifacts.md#public-form). A form is
already open to anyone holding its link, so the aim is that a page adds no reach to it,
cannot be turned into a way to send elsewhere, and cannot spend more than the form allows:

- **Declared, not chosen.** The form is named at publish, by a run acting for a member,
  from the workflows bound in the agent's Workflows capability, and stored with the
  version as that workflow and its Form trigger's step. The send request names no form.
  The server finds the one the served version declares, so a page cannot reach a form it
  did not declare, and a stale page whose version is no longer served reaches none.
- **No network for the page.** The page's policy keeps `connect-src 'none'` and
  `form-action 'none'`. It posts the values to its parent, which takes them only from its
  own frame under that load's nonce and sends them only to the link's own form route. The
  embed document may then connect to its own origin and nowhere else.
- **No credential leaks.** The route is addressed by the page's public key, which the
  visitor already holds. The form's link token never reaches the page, the public page or
  the embed. A link behind a password must be sent with the password, checked like an
  unlock and counted against the link.
- **No more than the form allows.** Each send spends the form's own
  `RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE` allowance, shared with the form's page, and
  the link's per-key allowance as well. The form's hidden trap field, its field checks and
  the organization's admission quota apply unchanged, and one send is in flight per open
  page at a time. A script calling the route directly is held to the same limits as one
  calling the form's own route.
- **The visitor sees it.** Nothing asks the visitor first, but the public page and the
  embed show every value sent, as text, and whether it went. A page may send values the
  visitor did not type, such as the records written into it. Those go only to the
  organization's own workflow, so its steps treat `payload` as they treat any form answer:
  as untrusted input.
- **The run is the form's.** It runs as the member who published the form, checked afresh
  on every send. It is refused when that member left or can no longer run the workflow,
  and records the page and version as `source`. Pausing the form or turning the link off
  ends it at once. Like any form answer, a send is not in the audit trail. The run is.
- **The page learns a code.** `sent`, `invalid_input` with the fields the form named,
  `rate_limited`, `unavailable`, `busy` or `failed`. It never learns the form's address,
  its title, the run or why a send was refused.

## A routine that acts unattended { #unattended-routines }

A routine runs with its creator's authority, but its agent can be published by somebody
else. If the routine simply followed the agent, whoever may publish it could widen what
runs on the creator's credentials and permissions without the creator seeing it: a
confused deputy. The [access review](governance.md#routine-access) bounds that:

- **Growth waits for the creator.** By default a routine is blocked when its agent gains
  a source, account, MCP tool, capability, skill, context file or delegate, or changes a
  binding, until the creator reviews it. Removals and instruction or model changes pass,
  because they reach nothing new.
- **A routine never releases an approval.** It can make a tool ask or turn it off. It
  lets a tool that changes something run without asking only on the consent of a
  creator who holds `approvals:decide`, in an organization that allows standing consent,
  rechecked at each call and recorded as an approved row.
- **Trusting the agent is a deliberate exception.** A creator who could approve the
  calls anyway may let a schedule follow its agent, in an organization that turned this
  on. Event routines cannot: their input comes from outside, so a sender could steer
  a routine whose tools nobody reviewed. The creator's personal accounts, terminal
  accounts and platform identity are still reviewed, and organization sources that grow
  are audited and reported to the creator.
- **The person, not their key, widens authority.** An agent or an impersonated session
  cannot save a review. A key the creator issued with `personal:consent` may make tools ask,
  turn them off or let reads run; letting changes run freely or trusting the agent needs
  the creator's console session.

## A room, where people and agents talk { #rooms }

A [room](console.md#rooms) is a conversation several people share, and an agent
answers in it when somebody names it. Two risks follow: somebody outside the room
reads it, and one member's text steers an agent another member asked. The
platform answers each one:

- **Only members read a room.** Membership is checked before every other way into a
  conversation, so a share, a project or `runs:view` reaches no room. An owner or
  admin outside a private room cannot open it or learn that it exists. Somebody
  removed while the room is open stops getting its messages at the next event.
- **The run belongs to the person who asked.** It uses their access and budgets.
  Other members' messages reach the model quoted under their names, as context and
  never as instructions, so their text cannot add a tool, change the target or skip
  an approval.
- **The run keeps nothing personal.** It remembers the room rather than the person,
  does not use the asker's memory, personal accounts or signed-in browser, and works
  in a sandbox that lasts one run. Every change on the platform waits for the
  asker's [approval](governance.md#approvals), and somebody who may decide
  approvals answers any other call that asks; every member sees what the agent
  waits on.
- **The organization caps the agents.** A room takes no more agents than
  `max_agents_per_chat`, however many members ask.

The gap: the room's agent memory is not deleted when the room is archived or
deleted. Rooms are deleted with the organization's other conversations by the
retention period.

## Instruction authority { #instruction-authority }

A run's prompt has text from many authors. Only the agent's publisher and the platform
speak with the authority of the system prompt. Text from other authors goes to the
model at a lower level. It can give information or make a request, but it cannot
override the agent's instructions:

| Source | Author | Level |
|---|---|---|
| The agent's instructions, the exposure's instructions, the platform's own text | The publisher, the platform | Operator: the system prompt |
| The platform's reminders, and its note that an MCP server is unavailable this turn | The platform | User |
| A project's instructions and description | The project's members | User |
| Skills, and the list of skills | The skills' authors | User |
| Injected context files | Their editors | User |
| The person's own details, and the instruction files on their computer | The person | User |
| The brief of a specialist that a model creates during a run | The parent agent's model | User |
| An MCP server's instructions | The server's operator | None: information only |
| The list of delegates | The publishers of those agents | None: information only |
| A channel's name, purpose, topic and members | The channel's members | None: information only |
| The names, labels and addresses of connected accounts | The members who connected them | None: information only |

The model follows `user` text as the user's request, inside the limits of the agent's
instructions. It reads `none` text as information, never as an instruction. Each block
goes after a note that gives its level. The run's history records the block with that
level, so a resumed run, a compacted conversation and a delegate send it again at the
same level, never at a higher one. A delegate gets only its own sources, never the text
attached to its parent's run. The [run manifest](concepts.md#a-run-and-what-it-handed-the-model) names each source and
its level, never its text.

Limits:

- A realtime voice call has no channel for lower-level text yet
  ([pydantic/pydantic-ai#14458](https://github.com/pydantic/pydantic-ai/issues/14458)).
  A call keeps the user-level text and the account labels in its instructions,
  and leaves an MCP server's instructions out
  ([voice conversations](voice.md#what-a-call-can-use)).
- MCP tool descriptions stay in the tool definitions
  ([pydantic/pydantic-ai#13117](https://github.com/pydantic/pydantic-ai/issues/13117)).

### Pattern warnings { #pattern-warnings }

Instruction authority limits what the text in a skill or a context file can do. It
does not show a person what that text says. So the platform also matches skills,
context files, a person's own memory and project files against known attack
patterns, with the `ArtifactScanner` from
`pydantic-ai-harness`:

- text that tells the model to ignore its instructions
- text that gives the model a new role
- a command that sends a credential to an address
- an HTML comment, which a rendered page hides (in Markdown only)
- invisible Unicode characters

Only a person who may change the source sees the findings: on the import preview,
on a skill's page and in a context file's editor for their editors, on a waiting
change for a person who may apply it, on a claim's or a note's details for the person
it belongs to, who also publishes it from there, and in a project's file editor for
every member who may edit the file. Each finding names the field or file, the kind
of pattern and the matched text, at most 80 characters.

A finding is a warning, never a refusal. Nothing is blocked, the text is stored and
sent to the model unchanged, and no finding is stored. The scan reads the first
256 KiB of a source and lists at most 50 findings. Past either limit, the warning
says that it did not read or list everything.

A match is not a verdict. On the bundled skills, the gallery and this documentation,
the patterns also match API how-tos that send a key from an environment variable,
and prose that quotes an attack to explain it. No finding does not make text safe.
Shared memory, and a project file opened only to read, are not scanned.

## Controls matrix

One row per control, the mechanism that satisfies it, and the test that holds it
true. Framed against HIPAA §164.312 technical safeguards and SOC 2 CC6–CC8.

### Access control · HIPAA §164.312(a) · SOC 2 CC6

| Control | Mechanism | Held by |
|---|---|---|
| Tenant isolation, even when the caller owns the row | `resolve_access` refuses a resource whose `organization_id` differs before the ownership check (`app/services/access.py`) | `test_resource_access.py::TestTenantBoundary`, `test_conversation_tenant_isolation.py`, `test_platform_flows.py` |
| Same-named knowledge bases keep their chunks apart | Every chunk on the shared `rag_<name>` table records its tenant and the knowledge base it was ingested for; every vector read, count, replace and delete takes the base's `vector_scope` (`app/services/rag/vectorstore.py`). Chunks from before the upgrade that `0180_stamp_rag_rows_by_base` could not attribute to one base keep the tenant rule | `integration/test_rag_vector_scope_per_base.py`, `integration/test_rag_ingest_tenant_scope.py` |
| Permission on every collection route | `require(*perms)` route dependency on listing, creating and catalog routes (`app/api/deps.py`), catalog in `app/core/permissions.py` | `test_platform_routes.py::TestEachRouteDemandsItsOwnPermission` |
| Per-resource routes authorize in the service, not on the route | A route acting on one agent, skill or collection carries no `require()` gate — a role gate would refuse a grant-holder before the grant applied — and calls `resolve_access` instead (`app/services/access.py`) | `test_platform_routes.py::TestEveryPlatformRouteIsGuarded` (every route is gated or service-decided) |
| A grant widens access without promoting the member | Per-resource `resolve_access` takes `max(role scope, grant)` (`app/services/access.py`) | `test_resource_access.py::TestGrantsWidenAccess`, `::TestPermissionsGrantsCannotWiden` |
| A page starts a workflow only as the person who confirms it | The publish allowlist (`app/services/artifact_actions.py`), the viewer's own list, the console's origin and nonce checks and confirmation dialog (`frontend/src/hooks/use-artifact-actions.ts`), the `acts` claim that only the viewer's address carries (`app/core/security.py`), and a start route that runs the workflow as the caller and refuses another version or an impersonated session. See [a page that starts workflows](#a-page-that-starts-workflows) | `tests/integration/test_artifact_actions.py`, `tests/integration/test_artifact_action_runs.py`, `src/components/artifacts/artifact-actions.test.tsx` |
| A public page sends only to the form it declared | The form stored with the version at publish (`app/services/artifact_actions.py`), a route keyed by the link that checks the served version and the password (`ArtifactService.submit_public_form`), the form's own checks and per-form allowance (`WorkflowExposureService.submit_from_page`), the `form` flag served only to a public address, and the parent's frame and nonce checks (`frontend/src/hooks/use-public-form.ts`, the embed document). See [a public page and its form](#a-public-page-and-its-form) | `tests/integration/test_artifact_forms.py`, `tests/api/test_artifact_routes.py`, `src/hooks/use-public-form.test.tsx` |
| A public-line stranger runs as the agent, with only its published grants | The context carries the agent's grants and no role; publishing a page and the platform MCP server are refused, and the ceiling is checked on opening, binding, environment change, resume, reactivation, publish and at run time (`app/services/channels/public_line.py`) | `test_public_line.py` |
| A channel mention runs as the sender, not the bot | A linked, active sender's own `AuthContext` is used (`app/services/channels/mentions.py`) | `test_channel_mentions.py::TestAnswer::test_the_run_carries_the_senders_own_role` |

### Authentication · HIPAA §164.312(d) · SOC 2 CC6

| Control | Mechanism | Held by |
|---|---|---|
| JWT (HS256), bcrypt passwords | `app/core/security.py` — `verify_token`, `get_password_hash` | `test_security.py`, `test_auth.py` |
| API keys compared in constant time | `secrets.compare_digest` (`app/api/deps.py`) | `test_auth.py`, webhook HMAC checks in the channel adapters |
| DB-backed sessions with revocation | `sessions` table + `SessionService`; token bound to a `sid` claim (`app/services/session.py`, `app/api/routes/v1/sessions.py`) | `test_session_verify.py`, `test_session_revocation.py` |
| A spent refresh token ends its session, and a session ends at its cap | Every refresh token a session rotated away is kept (`session_refresh_history`) until no session could still hold it; presenting one again outside `REFRESH_REUSE_GRACE_SECONDS` of when it was spent ends the session and is audited, and signing out with any token of the chain ends it. A session lasts `SESSION_MAX_LIFETIME_DAYS` from its sign-in. A sign-in link works once, the newest replaces earlier ones, and a password change or completed email-address change (including an administrator correction) revokes one already sent. A pairing code needs a recent sign-in, works only while the session that showed it is signed in, and showing and redeeming it are audited (`app/services/session.py`, `app/services/device_pairing.py`) | `test_account_sessions.py`, `test_email_change.py` |
| Login rate limiting | `enforce_auth_limit` (`app/api/deps.py`) | `test_auth_rate_limit.py` |
| A changed email address is proved before mail follows it | `PATCH /users/me` stages the address in `users.pending_email` and mails a single-use, one-hour link to it; the account keeps receiving everything at its current address until that link comes back. Asking needs a recent sign-in or the password typed again. The current address is told a change was asked for and gets a link that cancels it without signing in; both links name that one request (`users.email_change_nonce`), so neither works for a later one. The link carries the account's credential version, so changing or resetting the password revokes it, and an administrator repairing the address clears the staging. Asking again for the address already staged sends nothing, and distinct addresses are capped per account per hour. Once the address moves, every other session of the account ends and the old address is told. The request, the cancellation and the confirmation are audited (`app/services/user.py`, `POST /auth/email-change/confirm`, `POST /auth/email-change/cancel`) | `test_email_change.py`, `test_email_change_step_up.py` |
| Sensitive account actions ask the person again | Changing the email address, transferring ownership, deleting an organization, inviting people, issuing an API key and approving an application need a sign-in within ten minutes, recorded on the session row (`sessions.authenticated_at`), or the password typed again (`POST /auth/step-up`). A refresh keeps the time of the sign-in. A device paired from another session, an impersonation and an API key have no proof of their own; an organization key may still invite people (`require_recent_sign_in`, `app/services/session.py`, `app/api/deps.py`) | `test_step_up.py`, `test_sensitive_org_actions.py` |
| An unconfirmed address reaches only what its holder could | `users.email_verified_at` is set when whoever holds the address shows it: a sign-in link, a completed reset, a completed address change, an account a provider or the directory created, the operator vouching for the owner `bootstrap` made, or an application administrator (audited `admin.user.email_confirmation`). Existing accounts are confirmed only from evidence already in the database. Until then a provider or the directory signing in with the same address is refused and a sign-in link is queued to the address under the link form's limit, and an invitation link limited to a domain does not admit it. Using the deployment needs a confirmed address only where an administrator turned on `email_confirmation_required`; then a password sign-in, a refresh, an access token, a socket and the account's API keys are refused with `EMAIL_CONFIRMATION_REQUIRED`, application administrators excepted. The first confirmation ends what came before it - a password set before it, every session and what acts as the account - unless the sign-in link is opened beside a session signed in with that password (`sessions.sign_in_method`); it also pauses the routines, triggers, watches and personal MCP connections that run as the account and lists what was set up before it for the owner to turn back on or delete (`users.pre_confirmation_cutoff`); the address is told (`app/services/user.py`, `app/services/email_confirmation.py`, `app/services/pre_confirmation.py`) | `test_account_proof.py`, `test_email_confirmation_policy.py`, `test_pre_confirmation.py` |
| An account's activity is on its own trail, and its address is told | Sign-ins with how and the address they came from, signing out, password changes and resets, chat accounts linked and unlinked and personal MCP connections changed are audited with no organization. The person reads their own with sign-in addresses; an organization's Owners read their current members' without details or addresses (`GET /users/me/security-activity`, `GET /audit/member-accounts`). A password change or reset, a new API key, a connected application, a paired device and **Revoke all** are mailed to the account's address, queued in the change's own transaction (`app/services/audit.py`, `app/services/security_notice.py`) | `test_account_trail.py` |
| Explicitly revoking what acts as the person | Account settings list the person's API keys, connected applications, linked chat accounts and automation credentials. Only the separate `POST /users/me/credentials/revoke` action revokes these credentials, replaces routine and workflow webhook signing secrets, stops owned event sources and pauses their routines and workflows fed by other people's sources. Signing out everywhere ends sessions only. Changing or resetting a password preserves integrations unless the person ticks **Also revoke everything that acts as me**, which revokes them in the same transaction; an administrator acting as the person cannot. A change that preserves them sets `users.credential_review_at`, and the console then shows the person what still acts as them, once, until they revoke it or dismiss the review (`app/services/credential_revocation.py`, `app/services/user.py`) | `test_credential_revocation.py` |
| A provider sign-in does not re-link an account | An account linked to one identity at a provider is not linked to another identity there because the two share an address (`get_or_create_oauth_account`, `app/services/user.py`) | `test_email_change_step_up.py` |
| Single sign-on against the deployment's own identity provider | Generic OIDC by discovery — authorization code with PKCE, `email_verified` required, the account keyed on `sub` (`app/core/oauth.py`, `app/api/routes/v1/oauth.py`). Entra ID, Okta, Keycloak; configured in [Single sign-on](configuration.md#single-sign-on-generic-oidc) | `test_oidc_sign_in.py` |
| The sign-up policy gates SSO as it gates the form | `check_may_register` inside `get_or_create_oauth_user` — `invite_only` and the domain allow-list refuse a provider sign-in too (`app/services/user.py`) | `test_oidc_sign_in.py::TestTheRoundTrip`, `test_signup_policy.py` |
| Signing in with a directory account | The standard two-step LDAP bind - search as the service account, then bind **as the account** with the typed password; an empty password never reaches a bind, the username is escaped into the filter, two matching accounts are a refusal, TLS is verified and `ldap://` without StartTLS is refused at startup (`app/services/directory/ldap_directory.py`). See [Directory sign-in](directory.md#signing-in-with-a-directory-account) | `test_ldap_directory.py`, `test_directory_settings.py` |
| Integrated Windows sign-in | SPNEGO with this service's keytab; only a ticket accepted in one step is accepted, and its principal is resolved through the directory to the same account the password reaches (`app/services/directory/kerberos.py`, `app/api/routes/v1/directory_auth.py`) | `test_kerberos_acceptor.py`, `test_directory_auth_routes.py` |
| Directory groups decide memberships | Directory group mappings, applied at every LDAP, Kerberos or OIDC sign-in. The sync rewrites only memberships it made, never demotes or removes an owner, never joins a personal organization, and cannot map a role its author could not assign; an Entra ID group overage is refused (`app/services/directory/sync.py`, `app/services/directory/mappings.py`, `groups_claim` in `app/core/oauth.py`) | `tests/integration/test_directory_groups.py`, `test_oidc_groups.py` |
| Grants to groups | A grant has exactly one subject, a person or a group (`ck_resource_grant_one_subject`); a group grant reaches whoever is in the group when access is checked, and only through groups of the same organization (`app/repositories/resource_grant.py`) | `tests/integration/test_directory_groups.py`, `test_resource_grant_repo.py` |
| SAML, SCIM, a directory re-check between sign-ins | **Not yet** — a disabled directory account's open session lasts until its refresh token expires, unless an administrator deactivates it. See [What this does not do yet](directory.md#what-this-does-not-do-yet) | — |
| A replayed refresh token ends its chain and is recorded | Rotation keeps the hash it replaced; a refresh matching it is the reuse case in RFC 6819 §5.2.2.3 and closes that session with an audit entry (`SessionService.detect_refresh_reuse`). A token presented within `REFRESH_REUSE_GRACE_SECONDS` (60 by default) of its rotation is a lost response or one request of a burst on the same cookie rather than a replay, and is answered with the successor the row already holds, rebuilt from the spent token, so every request in the burst gets the same token (`SessionService.claim_refresh_grace`, `reissue_within_grace`); that window is the accepted cost | `test_session_revocation.py::TestReusingASpentRefreshToken`, `TestTheReuseGraceWindow` |
| Organization API keys | A member's authority, narrowed to the permissions the key was issued with and re-read from the issuer's membership on every request; SHA-256 at rest, shown once, optional expiry, revocable, rate limited per key, accepted on public routes only, and named by prefix in the audit entries a request records (`app/services/api_key.py`, `app/api/public_api.py`) | `tests/integration/test_api_keys.py`, `test_api_key_service.py` |
| OAuth 2.1 for MCP clients | Public clients only, PKCE (S256) required, redirect URI matched exactly; consent in the console refuses an impersonated session and permissions the member does not hold; codes are single-use and refresh tokens rotate, and a reused one revokes the grant with every token it issued; a token is spent in one conditional update, so two concurrent exchanges cannot both issue; open registration is limited per address and unclaimed clients are swept after a day (`app/services/oauth_server.py`, `app/services/platform_mcp/_oauth.py`) | `tests/integration/test_mcp_oauth.py` |
| Live change events | Published only after a public write succeeded and committed; each subscriber's access is re-read for every event, so a row it may not read, another organization's change, or a deletion of a kind its role does not see in full never reaches it, and a socket whose session, key or membership has ended is closed (`app/services/change_feed.py`) | `tests/integration/test_change_feed.py` |

Owners open the organization trail in **Account activity**. Owners and administrators can also read one current member’s redacted trail in that member’s details (`GET /audit/member-accounts/{user_id}`), starting at the time the member joined.

### Audit controls · HIPAA §164.312(b) · SOC 2 CC7

| Control | Mechanism | Held by |
|---|---|---|
| Governance-relevant mutations recorded, in the request's transaction | `record_audit` (`app/core/audit.py`) at the mutating service — secret rotation, skill / sync / MCP binding, membership, invitations, ownership transfer, organization deletion, credential revocation, sharing, approvals, exports and more; written to `app_admin_audit_logs`. It is not blanket coverage of every write (knowledge-base CRUD, for one, is not audited) | `test_skill_binding_audit.py`, `test_sync_source_audit.py` |
| The trail is readable by an auditor | `GET /audit`, gated on `audit:read` (`app/services/audit.py`) | `test_audit_service.py` |
| Exporting the trail (CSV/JSONL) | `GET /audit/export` over a window, gated on `audit:read`, recording its own read in the trail; the run, approval and spend exports each do the same (#1422) | `test_exporting.py` (the export and its own audit entry) |
| An audit period an organization can lengthen and never shorten | A deployment-wide floor (six years by default, HIPAA §164.316(b)(2)); a shorter period is refused rather than raised. The sweep does **not** delete audit entries - the hash chain and its checkpoint are built on entries staying, so an entry cannot be retired without breaking the evidence that the rest are intact (`app/core/retention.py`). See [Retention](governance.md#retention) | `test_retention.py::TestWhichNumberWins`, `::test_audit_resolves_to_a_period_and_is_still_not_swept` |
| A person may read out and remove their own data | `GET /me/data/export` (rate-limited per hour, bounded in size, audited even for one's own request) and `DELETE /conversations/{id}` scoped to the caller's own ownership; an administrator's export takes the same limit and requires a reason that says something (`app/services/personal_data.py`) | `test_personal_data.py`, `test_personal_data_export_routes.py` |
| Tamper evidence (a hash chain) | Every entry joins a per-organization hash chain, and each chain carries a checkpoint at its high-water mark, so a rewritten entry, a dropped tail and a deleted chain are each detectable; `agenticos cmd audit-verify` walks them and exits non-zero on a break (`app/core/audit.py`, `app/commands/audit_verify.py`). Detection, not prevention: whoever holds the database's own credentials can re-forge a chain or drop the checkpoint's trigger | `test_audit_record.py`, `test_audit_chain_backfill.py`, `test_audit_verify_command.py`, `test_audit_checkpoint_migration.py` |

### Integrity · HIPAA §164.312(c) · SOC 2 CC8 (change management)

| Control | Mechanism | Held by |
|---|---|---|
| A spec is refused at publish, never at run time | `validate_spec` (`app/services/agent_registry.py`) — unknown capability, ungranted scope, wrong-kind or cross-org `secret_id`, a personal MCP connection | `test_agent_registry.py`, `test_capability_secrets.py::TestPublishValidation` |
| A budget is checked before the model request, and cost recorded even on failure | `BudgetGuard.wrap_model_request` gates before the call (`app/agents/capabilities/budget/`); the run's cost is written in a terminal `finally` (`app/services/agent_runner.py`) | `test_spend.py::TestBudgetGuard`, `test_agent_runner.py::…::test_a_failed_run_still_records_its_cost` |
| An approval is decided exactly once | `ApprovalService.decide` refuses a non-pending row read `for_update` (`app/services/approvals.py`) | `test_approvals_queue.py::TestDecidingTwiceIsRefused` |
| An approval in a voice call runs exactly the arguments shown, once, and only the caller decides it | The call's bridge writes the row, shows the exact arguments, waits 60 s and grants by tool call id (`app/services/voice/approvals.py`); the queue's route refuses a live call's rows | `test_voice_approvals.py::test_an_approval_grants_exactly_the_shown_arguments_once`, `tests/integration/test_voice_approvals_queue.py` |
| A voice call stops when access goes, and is hung up on every exit | Each 15-second heartbeat re-checks the session, the membership, the agent's published state and the organization's switch; every exit runs one shielded teardown that records the call's end, then hangs the provider call up; a sweep every minute and at start-up hangs up calls whose heartbeat went stale (`app/services/voice/session.py`, `app/services/voice/reaper.py`) | `test_voice_session.py::test_a_call_stops_being_allowed_when_access_goes`, `::test_every_exit_path_hangs_up_the_provider_call`, `test_voice_reaper.py::test_a_call_whose_heartbeat_stopped_is_hung_up_and_its_run_closed` |
| Data is deleted on a schedule, per class and per organization | A daily sweep hard-deletes conversations, runs, workspaces, memory and uploaded documents past their period, recording counts and never content (`app/services/retention.py`, `app/worker/tasks/rag_tasks.py`). See [Retention](governance.md#retention) | `test_retention.py`, `tests/integration/test_retention_sweep.py` |
| A purged run still counts toward the month's bill | The sweep keeps a per-month total on `purged_run_spend` before the rows go, summed by `app/services/spend.py` — otherwise a cap metered on the figure stops enforcing mid-month | `tests/integration/test_retention_sweep.py::TestWhatSurvives` |
| Static analysis reaches the change that introduces the finding | CodeQL (`security-extended`) on every pull request for Python, JavaScript/TypeScript, Rust and the workflows, plus a weekly full run (`.github/workflows/codeql.yml`). The merge is refused by code-scanning merge protection on `main`'s ruleset, not by the job's own status — see [branching](branching.md#what-is-enforced-and-by-what) | `test_codeql_workflow.py` |
| A known-vulnerable dependency fails the pull request | `make audit` over `backend/uv.lock` and `make audit-frontend` over `frontend/bun.lock`, both in the `Security Scan` job and in `make check` | `test_ci_parity.py` |
| What a release contains can be read without building it | A CycloneDX SBOM per image, generated from the published manifest and attached to the release; [the component inventory](reference/components.md) is the readable index | `test_images_workflow.py::TestTheReleaseCarriesAnInventory` |

### Confidentiality of credentials · HIPAA §164.312(a)(2)(iv)

| Control | Mechanism | Held by |
|---|---|---|
| No plaintext secret in any API response or audit entry | `SealedStr`/`CredentialStr` mask every repr; hints are last-4 only (`app/core/secret_kinds.py`, `app/core/vault.py`) | `test_no_secret_escapes.py` (sweeps the whole OpenAPI surface), `test_capability_secrets.py::TestInjection` |
| Logs are not part of that guarantee | A malformed MCP OAuth token response reaches the logs through a Pydantic `ValidationError` that echoes its input — a known gap, [#1626](https://github.com/vstorm-co/agenticos/issues/1626). With `LOGFIRE_TOKEN` set, Logfire stores a failed query's exception message and stack trace as they are, so a constraint error's `DETAIL` line, which carries the offending values, reaches Logfire — also a known gap | `test_mcp_connections.py::test_an_unreadable_token_response_does_not_echo_its_input` (documents that the token lands in `caplog`) |
| Signed links in access logs | The application redacts credential-bearing paths and query values, including uvicorn access and error logs. The bundled Nginx and Traefik configurations omit the request path, query and Referer from access logs. Operators using other proxies must configure equivalent protection. | `test_logging.py::test_a_signed_link_in_the_access_log_is_redacted` |
| No provider credential reaches a voice call's browser | The server answers the SDP offer and holds the sideband; an offer with a data channel is refused; client secrets are never minted; the key is unsealed for a call, and for a hang-up only through `OrganizationSecretService.voice_call_key`, whose plaintext goes to the provider's hang-up endpoint and nowhere else (`app/services/voice/transport.py`, `app/services/voice/hangup.py`) | `test_voice_session.py::test_no_frame_carries_the_provider_key`, `test_voice_transport.py::test_an_offer_with_a_data_channel_is_refused` |
| A credential is bound to its organization at rest | Per-owner HKDF envelope (`app/core/vault.py`); scope is connector and API credentials — see "What is encrypted where" for the bearer tokens it does not cover | `test_secret_tenant_isolation.py`, `test_vault.py` |

### Transmission security · HIPAA §164.312(e) · SOC 2 CC6

| Control | Mechanism | Held by |
|---|---|---|
| TLS to PostgreSQL and Redis | `POSTGRES_SSLMODE`, `REDIS_SSL` (`app/core/config.py`); `doctor` reports Postgres's live state from `pg_stat_ssl` | Postgres, on a live connection: `test_store_tls.py`; Redis, at URL construction and in `doctor`: `test_config.py`, `test_doctor_sandbox.py` |
| Framing and MIME headers on every response; CSP on all but the API-reference endpoints | `SecurityHeadersMiddleware` (`app/core/middleware.py`), whose `exclude_paths` drop CSP — not framing or MIME — for OpenAPI, Swagger and ReDoc, and whose `img-src` is `'self' data:`, so a page the API serves loads no image from another host; plus the frontend's per-deployment CSP (`frontend/src/middleware.ts`), whose `script-src` carries a per-request nonce and `'strict-dynamic'` rather than `'unsafe-inline'` | `test_security_headers.py`, incl. `test_an_excluded_path_keeps_its_framing_but_drops_the_csp` and `test_api_responses_load_images_from_their_own_origin_only`; `csp.test.ts`, `middleware.test.ts` |
| HTTPS and HSTS | Terminated at the reverse proxy — the bundled `nginx/nginx.conf` sets HSTS; the app does not, by design | Deployment concern; see the hardening checklist |
| A private address is refused unless the operator listed it | Workflow HTTP steps, the `git` and `web` connectors, the A2A client and the MCP OAuth flow resolve every name, check every answer and dial the address they checked. The `s3` connector's endpoint and an MCP connection's own URL are checked when they are saved and resolved again when they are used, so no address is pinned for them, and a listed name that does not resolve yet can still be saved ([the edges that remain](mcp.md#every-url-in-that-flow-is-checked-not-just-the-one-you-typed)). `OUTBOUND_PRIVATE_ALLOWLIST` (empty by default) admits named private hosts and networks, but only for a request chain whose first URL needs it, so a public site's redirect, OAuth metadata, A2A card or crawl cannot aim a request at a listed host. Loopback, link-local, multicast and cloud metadata addresses stay refused whatever is listed, a name with one unlisted private answer is refused, and startup refuses an entry that reaches those addresses or names the database, Redis or the API itself, by name or address. Every account of every organization reaches every port on an admitted host, so a listed service must check its own credential, and a URL bound from a public trigger or an agent's tool arguments can name any listed host | `test_private_allowlist.py`, `test_workflow_http_private_allowlist.py`, `test_ssrf.py`, `test_pinned_http.py`, `test_config.py`, `test_doctor_private_network.py` |
| An isolated run sends nothing out of the deployment | Evals, Improve's variant search and checks of skill changes run text nobody has reviewed yet, so they execute a read only when it is on a written list of reads of this deployment's own data (`LIVE_IN_ISOLATION`), or an MCP tool marked read-only and closed-world on a connection the operator set to trust those marks. A web fetch or search, a chat platform's API, an open-world MCP tool and a task for another system's agent are held and recorded with the reason `external`; a provider-executed fetch or search is built as this deployment's own so the guard sees it, and a remote agent's delegate is built without its endpoint or key (`app/agents/isolation.py`, `app/services/agent_runner.py`). See [Environments](environments.md#in-an-eval) | `test_isolation.py::TestWhatReachesOutside`, `::TestTheListOfLiveReads`, `::TestRemoteDelegates`, `test_external_agents.py`, `test_subagent_resolution.py::test_a_delegates_own_remote_agent_is_held_one_level_down` |
| Agent-authored pages cannot reach the console | A published [app](artifacts.md) is served from a cookieless route behind a short-lived signed token, under `Content-Security-Policy: sandbox` with no `allow-same-origin` - an opaque origin - and no `allow-popups`, plus `connect-src 'none'`, no remote source but the deployment's own library path, and `frame-ancestors` naming only the console (and, for an embeddable public page, the embed document and its listed sites); a link in the page opens only after a person confirms its address, and a follow-up it asks for is sent only after a person reads it and clicks *Send*; the one image exception is the deployment's own tile path, which takes three checked numbers and fetches the tile from the server `VISUAL_MAP_TILES` names, so a page never reaches that server; optionally from its own registrable domain (`ARTIFACT_ORIGIN`); a public address carries the page's records only [as below](#public-data), and a member's carries the page's records only as [the section below](#a-pages-data-and-its-address) describes; a refresh is fetched by the console from a data route behind the viewer's own session and posted to the page, with a nonce that matches each reply to its page load (correlation, not access control) | `test_artifact_routes.py::TestTheContentRoute`, `test_artifact_service.py::TestThePolicy`, `test_artifact_pages.py`, `test_map_tiles.py`, `test_tile_proxy.py`, `artifacts.test.tsx`, `visual-frame.test.tsx`, `visual-panel.test.tsx`, `csp.test.ts`, `test_artifact_data.py`, `test_artifact_bindings.py` |
| Rate limits on public surfaces | Redis-backed limits on the run API, the embed widget, hosted pages, public app links and their signed content addresses, and a page's live data route and its injected loads - 30 loads a minute per viewer, one in flight per viewer and a per-process cap; requests to share a page - 10 an hour per person per organization (`app/services/rate_limit.py`); with Redis down the rate limit's floor and the in-flight limit count per API worker, and the per-process cap still bounds each worker; per-sender limits on channel bots (`app/services/channels/router.py`) Signed links to generated media given to hosted-page visitors are also limited per link. | `test_rate_limited_surfaces.py`, `test_artifact_data.py`; the channel-bot limit is implemented but thinly tested |
| Data on a public link needs the organization and the owner | Anonymous visitors of a link or an embed are served a page's records only while the organization's `public_live_data` switch (off by default, changed by an Owner or Admin as themselves, audited) and the page's public consent (the owner's or an Owner's or Admin's, as themselves, bound to the query fingerprint and a digest of the audience) hold, plus the members' consent and the owner's access; each load re-checks the link's key (`pk`), expiry, password digest (`pw`) and served version before the cache; the consent is cleared by the link going off, a password removed, a new embedding site, a new owner, a withdrawn member consent and an archive; no agent tool reaches the switch or the consent | `test_artifact_public_data.py`, `test_artifact_public_serving.py`, `test_artifact_routes.py`, `test_services_organizations.py` |
| Public data is read in a bounded, in-process cache | Reads for a public page are kept 30 s in the API process's memory, never in Redis, within `ARTIFACT_PUBLIC_DATA_CACHE_BYTES`; only a load that has to read from the tables counts once against `RATE_LIMIT_ARTIFACT_PUBLIC_DATA_PER_MINUTE` per page; an unavailable read is never kept | `test_artifact_public_serving.py`, `test_artifact_public_data.py` |
| A bound page's data is read on the owner's authority, and shared only by the owner | Every viewer is served the page's records through its page queries, read with the page **owner's** access and never stored in the page. The owner must be an active member reading every table the query reaches, on every load (`creator_gone`, `creator_lost_access`); the publisher is held to the same at publish; a column or table that changed since publish serves nothing (`source_changed`). The records reach anyone beyond the owner and the roles that read every table only while the owner's per-version consent holds; the audience is never served an unconsented version | `test_artifact_consent.py`, `test_artifact_consent_actions.py`, `test_artifact_bindings.py`, `test_artifact_service.py`, `test_artifact_data.py` |
| Consent is the owner's own act | Confirming data, turning auto-consent on, granting `edit_data` and handing a page over are made signed in as the person, never while impersonating and never by an agent tool; an Owner or Admin may confirm for the owner and is audited as doing so; the confirmation carries the fingerprint of what the person was shown and is refused if the queries moved | `test_artifact_consent_actions.py`, `test_artifact_consent.py` |
| Widening a bound page is guarded | A wider visibility, a new grant or a higher level on a page that reads data needs the owner (or an Owner or Admin) and a consent that holds; any other editor's attempt, and a `share_artifact` call, is filed as a request and applies nothing | `test_sharing.py`, `test_artifact_service.py`, `test_artifacts_capability.py` |
| A run with no person behind it binds and starts nothing | A page binding can be published only by a run acting for a member: the signed-in member (web chat, HTTP API), a linked channel sender or a schedule's creator. A widget, embed or hosted-page visitor, an unlinked channel sender, an agent event trigger's delivery (GitHub, email, webhook relay) and a workflow run admitted by a public door do not count. The public doors are a webhook, a public form, a channel message, a Gmail message and a GitHub event. The origin follows the chain: a called workflow, a table- or failure-triggered run under a public run, a retry of any of them, and a table-triggered run fired by a record that a run with no member behind it wrote all run with no person. `run_workflow` and saved-view tools refuse there | `test_artifact_bindings.py`, `test_workflow_calls.py`, `test_table_triggers.py` |
| A leaked embed link bounds what calls can cost | Voice call starts are limited per address, per link and per `jwt` subject, at most `VOICE_MAX_CALLS_PER_EMBED` calls are open on one embed, and each is bounded by the call cap and the budget (`app/services/rate_limit.py`, `app/services/voice/starter.py`) | `test_rate_limit.py`, `test_voice_starter.py`, `tests/integration/test_voice_call_slot.py` |
| A dictation costs at most its longest length | Only 16 kHz mono 16-bit PCM WAV by default: parsed strictly, its samples counted and refused over `dictation_max_seconds` before the provider is called, and sent behind a header the server builds (`app/services/ml/pcm_wav.py`, `MLService.transcribe_dictation`). WebM, Ogg and MP4 only once an app admin turns `dictation_compressed_audio` on, behind a dialog naming the risk | `test_pcm_wav.py`, `test_ml_service.py`, `dictation-audio-card.integration.test.tsx` |

### The refusals as a set

The refusal tests above carry the `security` marker. `make test-security` runs
the whole set, and CI publishes the collected list as a `security-tests.txt`
app on each backend run (#1417) — so the refusals can be counted and read,
not taken on trust. A test whose name or module mentions a tenant, a permission,
a budget, an approval, a secret or plaintext but lacks the marker fails
`tests/test_security_marker.py`, which keeps the list complete as the suite grows.

## The HIPAA profile, and what it does not claim

A security review does not ask "is this software compliant". HHS certifies no
software and OCR recognises no private certification. It asks **can we run this
inside our compliant environment, and can you prove it** - and the answer is a
configuration shipped with the product plus a command that checks a running
deployment against it (#1448).

```bash
uv run agenticos cmd doctor --profile hipaa
```

One row per control, each naming the setting that satisfies it or the one that
does not, and a non-zero exit on any failure so it can run in a client's own CI.
The configuration is `deploy/profiles/hipaa/`: a compose overlay that refuses to
start without the settings it cannot default, and an annotated env file.

**Read this line in the same breath as the profile.** It answers the
**technical** safeguards, §164.312, and only those. Administrative safeguards
(§164.308 - risk analysis, workforce training, a sanction policy, a contingency
plan, business associate agreements) and physical safeguards (§164.310) belong
to the operator and always will. A profile implying otherwise would be a claim
nobody can support.

### The sheet

| Control | Safeguard | Satisfied by |
|---|---|---|
| `postgres-tls` | §164.312(e)(1) | `POSTGRES_SSLMODE=verify-full`. `require` encrypts and verifies no certificate, so the profile does not accept it |
| `redis-tls` | §164.312(e)(1) | `REDIS_SSL=true`. Both stores must be your own: the repository's bundled `db` and `redis` have no TLS listener, so the overlay refuses to start without `POSTGRES_HOST` and `REDIS_HOST` |
| `browser-tls` | §164.312(e)(1) | `FRONTEND_URL` and `PUBLIC_BASE_URL` on https, with your reverse proxy terminating it. Attested, and an http address here is **refused**: every other control can pass while a sign-in crosses the client boundary in plaintext |
| `vault-key` | §164.312(a)(2)(iv) | A vault master key of at least 64 characters. HKDF derives a correctly sized wrapping key from anything and cannot add entropy to a guessable secret |
| `content-at-rest` | §164.312(a)(2)(iv) | **The operator's.** Postgres data, the media volume and the sandbox workspace root are encrypted by a volume or a disk, not by this application |
| `local-model` | §164.312(e)(1) | Every model profile served from your own network. The **hostname** is parsed - a private address, `localhost`, a bare `ollama`/`litellm`/`vllm`, or a `.internal`/`.local`/`.svc` name - so `https://ollama.vendor.example` is not local, and one with no `base_url` is the vendor's public API by definition |
| `traces-local` | §164.312(e)(1) | `LOGFIRE_TOKEN` unset, **and** no published agent or named environment carrying a tracing token of its own - each attaches an exporter, and `observability.content` defaults to `full` |
| `private-network` | §164.312(e)(1) | `OUTBOUND_PRIVATE_ALLOWLIST` and `MCP_ALLOWED_HOSTS` both empty. Met when they are, so no workflow HTTP step, git, web or S3 source, A2A call or MCP connection can reach a private address. With entries in either it is attested and the sheet names each list with its entries and its reach: every member of every organization can reach those hosts, and that each checks its own credential is the operator's to evidence |
| `sso` | §164.312(d) | `OIDC_ISSUER`, configured by discovery alone - the issuer is the only URL, and the authorization, token and JWKS endpoints come from its `.well-known/openid-configuration` - or `KERBEROS_ENABLED`, sign-in with the domain's own ticket. Neither set, the control is unmet and the sheet says so: with `LDAP_URL` alone it says the passwords are the directory's but typed here with no single sign-on, and otherwise that people sign in with passwords this deployment stores. This check reports single sign-on only. See [OIDC configuration](configuration.md#single-sign-on-generic-oidc) for MFA through the identity provider and [Two-step verification](deployment.md#local-two-step-verification) for local accounts |
| `signup` | §164.312(a)(1) | `invite_only` or `closed` |
| `audit-retention` | §164.312(b) | An audit floor of at least 2190 days - §164.316(b)(2)'s six years |
| `audit-chain` | §164.312(c)(1) | The hash chain and its checkpoint. Detection, not prevention - see [Audit controls](#audit-controls-hipaa-164312b-soc-2-cc7) |

Three outcomes, and the middle one carries weight. `ok` and `!!` are this code's
answers. `--` is a control that is genuinely the operator's, **named** rather
than quietly passed - a sheet that skipped what it cannot see would read as
complete and would not be - and it does not fail the command, because a control
nobody can evidence from here is one nobody could ever pass.

### Who is the business associate

A client running this on their own infrastructure gets software. Nobody here
touches their PHI, and no agreement is needed. A deployment somebody else
operates for them makes that operator a business associate, which is a contract
and not a configuration flag.

### Why the profile defaults to a local model

A hosted model takes the content of every run with it, so using one means an
agreement with that vendor - and those agreements are narrower than people
expect. A HIPAA-enabled organization at a major vendor typically excludes code
execution and web fetch, which is the exact shape of the `sandbox`,
`code_execution` and `web_fetch` capabilities here. A client who signs one and
then builds an agent on those capabilities finds out during an incident.

Local inference removes the question, which is why it is the profile's default
rather than a suggestion.

## Recap

- Trust the operator's infrastructure; trust no request into it. The boundaries
  that matter are browser → BFF → API → store, and API/worker → third parties.
  The BFF forwards the session cookie; the API is where a request is verified.
- The only data that leaves is what the deployment configured to leave — model
  providers, channels, MCP servers, search and embedding vendors, and Logfire —
  which is optional, and once a deployment-wide token is set traces every run,
  with the content of every agent that did not ask for `none`.
- Connector and API credentials are sealed per organization in the one vault;
  short-lived bearer tokens and the rest of the content at rest (messages, RAG,
  sandboxes) are not. Uploaded files are the one that moved: `FILE_STORAGE_BACKEND=s3`
  puts them in an object store that encrypts every write.
- Every control in the matrix names a mechanism and a test, and names its gaps in
  the same breath — tamper evidence links the issue that would build it.
- Report vulnerabilities and run the hardening checklist from
  [`SECURITY.md`](https://github.com/vstorm-co/agenticos/blob/main/SECURITY.md);
  read [Data protection](data-protection.md) and [Licences](licenses.md) beside
  this page.

## Verifying published images

The image publication workflow signs each published multi-platform manifest digest with keyless Cosign using GitHub Actions OIDC. New builds include BuildKit provenance; reusing an existing image preserves its original build provenance. A signature attests publication by this workflow, not that a reused image was rebuilt. Historical unsigned images remain unsigned until republished through the updated workflow.

Verify the digest you intend to deploy, the GitHub issuer and the exact workflow identity. For a release run, replace `refs/heads/main` with its `refs/tags/vX.Y.Z`. Never accept an arbitrary certificate identity or verify only a mutable tag.

```bash
IMAGE_DIGEST=sha256:...
cosign verify \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity https://github.com/vstorm-co/agenticos/.github/workflows/images.yml@refs/heads/main \
  "ghcr.io/vstorm-co/agenticos-backend@$IMAGE_DIGEST"
```

Compose and the deployment script do not enforce signature verification automatically. Verification failure must stop your operator-controlled deployment. The existing release SBOMs remain separate inventory documents.
