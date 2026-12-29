---
name: channel-bot
description: Work with messaging-channel bots — Telegram, Slack, Mattermost, Microsoft Teams, Discord, Matrix, WhatsApp, Zalo or Feishu / Lark. Register a bot, route inbound messages through an agent, choose webhook vs polling, handle an @slug mention, or add a new channel adapter. Use when wiring chat into a messaging platform or debugging bot delivery, identity linking or "the bot answered as itself".
---

# Channels — Telegram, Slack, Mattermost, Teams, Google Chat, Discord, Matrix, WhatsApp, Zalo, Feishu / Lark

**Read `docs/channels.md`.** Code: `app/services/channels/` — a thick service with
per-platform adapters plus a router that funnels inbound messages into the **same**
agent pipeline as the web chat.

| File | Responsibility |
|---|---|
| `base.py` | Shared adapter interface |
| `telegram.py` | Telegram (aiogram v3) |
| `slack.py` | Slack (Events API + Socket Mode) |
| `mattermost.py` | Mattermost |
| `imessage.py`, `imessage_transport.py` | Company BlueBubbles Mac: bounded HTTP, separately authenticated webhook, text/files, optional tapbacks and numbered prompts; no polling |
| `teams.py`, `teams_auth.py` | Microsoft Teams over the Bot Connector's HTTP protocol (#1985): JWT-verified activities, Adaptive Cards, conversation references in `teams_conversations` |
| `google_chat.py`, `google_chat_auth.py` | Google Chat as a Chat app over HTTP: events verified by Google's ID token whose audience is the bot's own endpoint URL, replies through the Chat REST API as the service account (`chat.bot`), cards for prompts. Files are named, not uploaded - the API takes them only with user credentials |
| `discord.py`, `discord_protocol.py` | Discord over its Gateway and REST API, no library (#2079); the protocol module holds the pure payloads, chunking and the channel-visibility arithmetic |
| `whatsapp.py`, `whatsapp_payload.py`, `whatsapp_format.py`, `whatsapp_graph.py`, `whatsapp_window.py`, `whatsapp_templates.py`, `whatsapp_customers.py`, `whatsapp_inbound.py`, `whatsapp_nudge.py` | WhatsApp over Meta's Cloud API (#2076): HMAC-verified webhook batches queued durably in the webhook transaction and grouped per customer, Markdown converted and split to 4096 UTF-16 units, the Graph client (a refused token marks the bot down in the console list); the 24-hour window: the customer record the webhook keeps, late answers and fixed chat notices in the bot's utility template or held until the customer writes, and a one-button nudge before the window closes on a run awaiting approval |
| `feishu.py`, `feishu_auth.py`, `feishu_protocol.py`, `feishu_inbound.py`, `feishu_socket.py`, `feishu_frames.py`, `feishu_cards.py` | Feishu / Lark adapter, tenant tokens and signatures, payloads, WebSocket and webhook admission and durable card receipts |
| `matrix.py`, `matrix_protocol.py` | Matrix over the Client-Server API, no library (#2081): a `/sync` long-poll, threaded replies, `m.replace` edits, numbered prompts; the protocol module holds the pure content, mention and media rules. Unencrypted rooms only |
| `zalo.py`, `zalo_format.py` | Zalo over the official Bot API, one-to-one chats only: webhook only, its secret minted here and replaced with the token; no edits and no buttons, so whole answers and numbered prompts. The token is in the API path, so `_TokenTransport` adds it at the wire and no log or error carries it |
| `ingress.py` | Durable normalized admission, per-thread queue and same-sender additions at model boundaries |
| `reply_receipts.py` | Terminal reply snapshot and single submission fence; never replay model/tool effects |
| `router.py` | Inbound platform message → conversation/session → agent run → reply |
| `mentions.py` | `@slug` resolution, and the identity rules below |

Bots live in the DB (`channel_bots`), with per-user identity (`channel_identity`) and
per-thread session (`channel_session`).

Native acknowledgement belongs after admission: Slack Socket Mode message events,
`/agent` and message shortcuts await `ingress.admit_message`. Telegram's
`_MessageAdmission` request middleware queues `getUpdates` results before the SDK
can advance its offset; do not move persistence back into its detached message
handler. Discord metadata requests stay off the Gateway receive loop, then await
admission before routing. Prompt decisions keep their existing interaction path.

## Surface prompts

`formatting.house_style` supplies current defaults at run time. New binding rows
store no snapshot. The editor shows `default_prompt` directly in the input.
An explicit `prompt_replaces_defaults` edit replaces surface presentation text;
legacy prompts remain additions. Clearing restores live defaults. Identity,
authorization and environment context remain trusted runtime facts.
Migration `0183_channel_prompt_defaults.py` removes exact historical defaults.
Channel messages persist raw text and `channel_identity_id`; history author labels
are resolved just before dispatch by `ChannelReference`, so erasure removes the
labels as well. `build_message_history` carries opaque identity references;
`PreparedRun.channel_authors` preserves per-user-part attribution across provider
normalization and approval resumption. Completed-turn checkpoints also retain
opaque per-user-part references, keyed by timestamp, without storing display labels. `ChannelReferencePart` marks reference-only
parts omitted from run manifests. Screen editable reference values with the input
policy, keeping fixed transport metadata out of question checks. Keep JSON envelopes out of `Message.content`.
A decision made outside the chat (console, web chat, session API) continues the run through `app/services/channels/continuation.py`, and the endings made outside it (expiry, stop, a stranded run) post through `handback.post_notice`.
Channel metadata remains request-only reference data, outside system instructions
and the guarded input. Never infer identity or authorization from display labels.

## Automatic participation

`services/channels/observation.py` batches opted-in group messages through durable worker jobs. The binding owns the model, focus, channel scope and 20/1-minute intervals. It is off by default. Only native admitted human messages reach the bounded window; raw provider payloads and credentials never do. The tool-free decision and the main reply use the shared runner with source-agent budgets and guardrails. Main replies may use explicitly bound organization MCP accounts only, retaining allowlists, tool search and approvals. Never resolve personal or platform MCP credentials for an automatic turn. Refuse calls needing approval without parking; ask a participant to mention the bot for normal identity and approval handling. Re-check binding generation, bot admission fingerprint and active execution membership before model requests and delivery. Each paid window has a transactional, single-use claim; never replay uncertain replies.

## Tokens go through the vault

Bot tokens are sealed with `app/core/vault.py`, bound to the organization.
**`CHANNEL_ENCRYPTION_KEY` and the deployment-wide Fernet key are gone**, removed
before the chain was squashed into `0001_baseline`.
`channel_bots.secret_key_version` exists because the token is now an envelope
and a staged master-key rotation has to know which key sealed it. See the
`vault-secrets` skill.

## The mention invariants

These are the ones worth testing and the ones easiest to break:

- **A bot serves exactly one agent** - `uq_exposure_bot`, migration `0018`. So
  `answer_default` takes the single active binding without asking what a second row
  would have meant, and `@slug` is an alias for that agent rather than a router
  between several. Binding a second agent is refused by the service *and* by the
  database.
- **`@slug` resolves only inside the bot's organization.** A slug from another org is
  not found, not borrowed.
- **Linked members run as themselves, never as the bot.** In a room, an admitted
  unlinked sender runs under the binding creator's role (`viewer` without an
  active creator). Keep the sender's channel identity for attribution, not the
  publisher's personal accounts. `require_link` or `jwt_linked` forbids this fallback.
- **Direct chats require linking.** The one exception is a direct chat on a
  WhatsApp bot whose public line is on (`answer_unlinked_direct`): it runs *as the
  agent*, with only the spec's grants, and needs a spending ceiling. See
  `docs/channels.md#whatsapp-public-line`.

`tests/test_channel_mentions.py` and `tests/test_channel_bot_org_scope.py` pin these.

## Mattermost setup plugin

The installable Go plugin lives in the separate repository
[vstorm-co/agenticos-mattermost](https://github.com/vstorm-co/agenticos-mattermost).
It owns packaging, setup dialogs, local bot provisioning and plugin CI. This
repository owns the channel adapter, Vault API, identity checks and agent runner.
Read the plugin's README and AGENTS.md before changing that half. Do not copy its
source or build workflow back into AgenticOS.

The channel dialog offers manual token registration and plugin setup. Plugin
setup must not submit the manual form or invent a local connection; after setup
in Mattermost, refresh channel and exposure queries. Keep administrator setup
credentials ephemeral and sender authorization in the existing channel router.

## CLI

```bash
uv run agenticos cmd channel-add-bot \
    --platform telegram --name "Support" --mode jwt_linked
uv run agenticos cmd channel-list-bots [--platform telegram]
uv run agenticos cmd channel-test-message --bot-id <uuid> --chat-id <chat> --text ping
uv run agenticos cmd channel-imessage-check --bot-id <uuid> [--inspect]  # BlueBubbles setup/read-only check
uv run agenticos cmd channel-webhook-register --bot-id <uuid>
uv run agenticos cmd channel-webhook-delete --bot-id <uuid>   # back to polling
uv run agenticos cmd channel-public-line --bot-id <uuid> [--on|--off]   # WhatsApp public line
uv run agenticos cmd channel-forget-customer --bot-id <uuid> --by bsuid|phone
```

Omit `--token` for a hidden prompt. For automation, use `--token-file <protected-file>`
or `--token-file -` for stdin. Never put a real token in an example, shell history
or a process argument. These input options work for every platform; platform-specific
webhook/app secrets still follow their existing configuration contract.

Own-account setup commands are also available:

```bash
uv run agenticos cmd channel-add-email --name "Mail" --address agent@example.com --relay-config /private/path/relay.json --org <uuid>
uv run agenticos cmd email-relay-send --config /private/path/relay.json --message received.json
uv run agenticos cmd channel-add-sms --name "SMS" --account-sid <sid> --from-number <e164> --org <uuid>
uv run agenticos cmd channel-configure-sms-webhook --bot-id <uuid> --org <uuid>
```

Email relay validation and SMS webhook planning are offline by default. Email
submission requires `--send`; Twilio reads/writes require `--inspect` / `--apply`.
Do not send messages as a configuration check. Email still needs a trusted DMARC
receiver and a delivering deployment mail provider; it does not poll IMAP. Relay
HMAC keys are created exclusively in a private file for the customer-owned receiver;
the corresponding platform copy is sealed in Vault. Preserve Message-ID on retries.
Twilio setup verifies the existing number, account and SMS capability before writing
only its incoming URL/method. A request rate limit is not a spending cap.

There is no `cmd channel` group — the commands are flat, hyphenated names.

Access modes: `open`, `whitelist`, `jwt_linked`, `group_only`. `jwt_linked` refuses
an unlinked chat account everywhere on its own; `require_link` is the switch that
makes the *other* modes refuse in a channel too (#639).

## Webhook vs polling

- **Polling (dev)** — the adapter long-polls; no public URL needed.
- **Webhook (prod)** — the platform POSTs to a route under `api/routes/v1/`.
  **Verify the signature or secret before processing anything** (HMAC for Telegram,
  signing secret for Slack, the Bot Connector JWT for Teams - `TeamsAuth.verify`,
  which needs the network and so is not `verify_webhook_signature`).
- **Google Chat is push only** too - `/api/v1/google-chat/{bot_id}/events`, verified by
  `GoogleChatAuth.verify` against the bot's own endpoint URL as the audience.
  Members link explicitly in a direct message. Bind cached Chat API access tokens
  to the bot row and its sealed credential. A reply for an existing thread must
  stay in that thread, and a failed continuation after the final edit is partial
  delivery.
- **Teams is push only** - there is nothing to poll, and a reply needs the
  conversation's `serviceUrl`, which the route records on every activity.
- **Discord is stream only** - everything, interactions included, arrives over
  the bot's Gateway connection. `STREAM_ONLY` in `webhooks.py` makes the schema,
  the service and `channel-webhook-register` refuse a webhook for it. An
  interaction must be acknowledged within three seconds, so the adapter defers
  first and does the work after.
- **WhatsApp is push only too** - Meta's `X-Hub-Signature-256` is checked over the raw body
  with the app secret (`verify_signature`), never skipped for a bot without one. A
  customer is a business-scoped user id, never a phone number, and the number is
  never logged. One Meta app has one callback URL for all its numbers, so
  `WhatsAppInbound.route_others` hands a change for another number to the active
  bot registered for it, and only when that bot's own app secret verifies the body.
- **Feishu / Lark** takes both subscriptions on one outbound WebSocket (default)
  or one HTTPS webhook. Bind the bot to its edition (`cn` or `intl`), App ID and
  tenant. On sockets recheck the active bot and generation per event and ACK
  only after the queue write commits. On webhooks verify the raw signature before
  decrypting business events; only the encrypted, token-checked address challenge
  may omit the signature. Scope `open_id` and rooms by organization, edition,
  app and tenant. Queue messages by native message ID and card presses by event
  ID in the request transaction. Recheck the current card receipt, authorization
  generation and member in the worker. Group deliveries must use the original
  root message, never the topic ID or a fallback to the main chat.
- **Matrix is stream only too** - a homeserver has no outgoing webhook; the bot
  long-polls `/sync`. Its `next_batch` is kept in Redis per bot and account, and an
  account's first sync skips the backlog. Room ids carry a colon, so the chat id is
  `room_key(room_id)` (percent-encoded) and every adapter call decodes it with
  `room_of` - never pass a raw room id to `split_thread`.

## Adding an adapter

1. Implement `services/channels/<platform>.py` against `base.py`: parse inbound into
   the normalized message, send outbound.
   Anything per bot the connection needs before it opens - a server address, an
   app token - is registered in `prepare_connection`, the base hook the supervisor
   calls on every adapter; do not add a differently named method for it.
2. Wire it into `router.py` so inbound reaches the agent and replies stream back.
   **Do not fork the agent pipeline** — one runner behind every surface is the whole
   design.
3. Add a signature-verified webhook route and/or a polling entrypoint. A polling
   entrypoint runs its session under `supervise_stream` from `base.py` — the one
   reconnect loop — and raises `ChannelNotConfigured` for anything a retry cannot
   fix (a missing token or URL, a token the platform rejects); do not hand-roll a
   `while True` with its own sleep.
4. Reuse the existing conversation/session model.
5. Respect the per-group/per-thread concurrency controls already in the adapters.

## Where charts come from

Two halves, and the split is the point. The `charts` capability
(`app/agents/capabilities/charts/`) owns the **spec**: `create_chart` returns a
`ChartSpec`, which the web chat renders with Recharts and a replay draws again.
A chat platform can render neither, so `services/channels/chart_png.py` owns the
**channel raster**: `mentions.drawn_chart` takes the turn's last chart call and
`render_chart_png` rasterises it to a PNG the adapter attaches. `RENDERERS` there
is one entry per `ChartType`, held equal to the capability's list by
`tests/test_channel_charts.py` — a new type is added in both places or fails
there. There is no `chart_render.py`; the file is `chart_png.py`.

## Coverage

`app/services/channels/mentions.py` is in the gated platform layer at 100%. The
adapters are template-inherited and are not. See the `backend-tests` skill.


## Discord server admission

`AccessPolicy.discord_guild_ids` is the operator's persisted server allowlist.
Empty means DM-only, including for a private bot already installed elsewhere.
The service and the startup/catch-up pass forward these IDs through
`open_inbound_stream` and `prepare_connection`; each edit reopens the stream.
READY and GUILD_CREATE do not approve a server. Non-outage GUILD_DELETE forgets
it, and join-specific check markers prevent a stale public-status result from
releasing a re-added server. The router checks the persisted policy again.

`/ask` defers privately before I/O, resolves its parent/thread key, and preflights
access before posting a separate public question. A link invitation consumes the
identity's rate limit before minting its bearer token. Console transcripts need
both VIEW_CHANNEL and READ_MESSAGE_HISTORY. Keep signed CDN queries out of logs
as well as request tracing.

## Admission transaction

`ChannelMessageRouter._route_inner` commits the admitted identity, session and conversation after access and rate-limit checks, before prompt resumption or run preparation. Platform MCP credentials are minted in an independent transaction and their provenance references the conversation. A flush alone leaves that foreign key target invisible. A failed admission commit must prevent preparation and credential minting.

## Thread context and admission

Ordinary native messages and webhooks enqueue `PROCESS_CHANNEL_MESSAGE` in the receiving transaction. Keep provider credentials and arbitrary raw envelopes out of its payload. Per-thread concurrency is enforced by the durable queue. Commands `status` and `stop` use the system pool to reach a running task; only its sender can control it.

Automatic context is thread-only. `_sync_thread_context` imports a bounded page and later deltas, stores native receipts in `channel_message_sources`, and appends reference-only messages to the canonical transcript. Reuse `ConversationService.model_history` and its compaction; never rebuild the original transcript over an existing summary. A partial read must say what was omitted. `/new` advances the native cursor so it does not reload the conversation just reset.

Personal service diagnostics report missing identity and connection separately. A personal source does not make a group destination private. Readiness is configuration-only, for the current caller; it must not refresh credentials or claim provider authorization was tested.

Durable Mattermost edit admission checks the ignored-original Redis receipt once, then retains eligibility under a unique original-post edit key in PostgreSQL. Never re-check that expiring receipt after the thread queue wait. Resolve Telegram addressing before absorbing queued or in-process steering; slashless commands stay commands. Pending reply snapshots consume message retention quotas, and every terminal queue transition compacts duplicate reply bodies while keeping delivery identities and submission fences.


## Matrix private destinations

Matrix room keys are opaque: every native key retains the asserting homeserver; a private key retains the original recipient as well
as the room, and the thread key retains the root. Pass the complete key through
jobs, prompts, resumptions and file delivery; decode with `room_of` only at the
Matrix API boundary. Never rebuild an outgoing private destination from the bare
room ID. The adapter rechecks both original participants before sending private
content, so a membership change cannot release a queued or resumed private reply
into a group. Private and group turns use distinct conversation keys.

Matrix identities and pending `/link` requests are keyed by canonical configured
homeserver URL and native user ID. Always use `identity_scope(bot)` for identity
queries, including backfill authors and prompt decisions. Retain the source
server through durable ingress; reject old-server admission and resumptions after
a bot changes endpoint. Show that URL before consent and on connected accounts.
