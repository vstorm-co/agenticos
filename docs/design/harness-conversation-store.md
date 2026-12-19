# Harness ConversationStore and StepPersistence compared with AgenticOS

This page evaluates Pydantic AI Harness's `ConversationStore` and `StepPersistence`
against how AgenticOS stores conversations and recovers runs today. It is research
for issue #3583: a read-only prototype on an isolated dataset, measured numbers, and
what a crash leaves unsettled. It changes no product behaviour.

## Scope, versions and how it was measured

Upstream is read at the installed versions, `pydantic-ai-slim` 2.81.0 and
`pydantic-ai-harness` 0.81.0. The issue cites v2.77.0; links below pin `v2.81.0`:

- [Conversation Stores](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/harness/conversation-store.md)
- [Step Persistence](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/harness/step-persistence.md)

AgenticOS is read on `main` at release 1.127.0.

The two sides were measured differently, and every number below carries that caveat.
The Harness stores ran on SQLite files on one laptop (Apple silicon, Python 3.15). The
AgenticOS side is the checkpoint its own code would store for the same messages,
serialized in memory, because the local integration Postgres was not running. Bytes on
one side are a SQLite main file after `VACUUM` and a write-ahead log checkpoint; on the other, the JSON our code writes to a
JSONB column. Latency is SQLite's and says nothing about Postgres for either side.

## What each side stores

| | Harness `ConversationStore` | AgenticOS |
|---|---|---|
| Model history | A log of entries per conversation, each message's JSON stored once by SHA-256 | One checkpoint per conversation, `conversations.summary_messages`, replaced after every finished turn (`backend/app/db/models/conversation.py:153-173`) |
| Bound | None | 200 messages or 2 MiB, older messages cut with a notice to the model (`backend/app/services/message_history.py:32-33`, `:112-142`) |
| Instructions | Kept on every `ModelRequest` | Dropped before storing (`backend/app/services/message_history.py:42-60`) |
| Display transcript | Not its concern | `messages` and `tool_calls` rows, one per turn, kept in full |
| Text-only replay | Not applicable | Project chats, edit-shared chats, shared channel rooms and any thread without a usable checkpoint replay the transcript as text (`backend/app/services/conversation.py:586-601`, `:689-701`). A private channel DM with one author keeps its checkpoint and tool evidence (`backend/app/services/channels/router.py:3036-3040`) |
| A parked run | Not its concern; `deferred_tool_requests` travel with the conversation | The full message list in `agent_runs.paused_state`, cleared when the run ends (`backend/app/db/models/agent_run.py:505-510`) |
| Media | Parts of 64 KiB or more go to a content-addressed media table shared by every conversation | Kept inline, or offloaded by the `media` capability under the conversation's own prefix (`backend/app/agents/capabilities/media/_store.py:10-25`) |

`StepPersistence` has no AgenticOS counterpart. It records each run's settled steps as
snapshots, an append-only event trail and a ledger of tool effects. AgenticOS writes a
run's answer and tool calls only when the run segment ends
(`backend/app/services/transcript.py:425`), and keeps no per-step record.

## The prototype

`evals/conversation_store/run.py` builds a synthetic dataset and reads everything back
without changing it. Each turn is a prompt, a tool call, a 2 KiB tool result and an
answer, about 2 KiB of instructions, from a `FunctionModel`: no provider is called.
Every tenth prompt carries a 200 KiB image. Conversations alternate between two
scopes standing for two organizations, and some are forked at their midpoint. The
[README](../../evals/conversation_store/README.md) has the command and its options.

Two read-only cases are exercised:

- **Branching.** `fork(at=…)` makes a new conversation from the midpoint. Each forked
  source's revision and serialized messages are read again afterwards and compared.
- **Recovery.** A run with `StepPersistence` stops inside a side-effecting tool in two
  ways. In the first, the tool raises an exception nothing catches, and
  `StepPersistence.on_run_error` saves the live history before the error leaves the
  run. In the second, a child process runs the agent and exits inside the tool, so no
  hook runs; the parent reads the database after the child has gone. Each store is
  then read with `inspect_recovery`, `list_unresolved_tool_effects`, `continue_run` and
  `fork_run`, and no run is started from what they return.

## Measured results

| Dataset | Harness SQLite file | Messages held | AgenticOS checkpoints kept | AgenticOS checkpoint bytes written |
|---|---|---|---|---|
| 20 conversations × 30 turns, an image every 10 turns, 5 forks | 8.23 MiB | 2,400 | 18.55 MiB | 217.2 MiB |
| 20 × 30, no images, 5 forks | 8.02 MiB | 2,400 | 2.91 MiB | 45.2 MiB |
| 5 × 80, no images, 1 fork | 5.37 MiB | 1,600 | 1.22 MiB, capped at 200 messages each | 67.4 MiB |

| Dataset | Save p50 / p95 | Load p50 / p95 |
|---|---|---|
| 20 × 30 with images | 1.60 / 2.58 ms | 2.58 / 4.60 ms |
| 20 × 30 without images | 1.46 / 1.80 ms | 1.88 / 3.22 ms |
| 5 × 80 without images | 1.48 / 4.59 ms | 4.38 / 8.44 ms |

| Check | Result |
|---|---|
| Each fork left its source's revision and serialized messages unchanged | Yes |
| A second save from the same revision | Refused with `ConversationConflict` |
| A load naming the other scope | Returns nothing |
| The same messages saved again under the other scope | 0 new message rows |
| The source of a fork deleted | Message rows 2,400 → 2,340; the fork still loads its 60 messages |
| Every conversation deleted | 0 records, entries and messages; the 1 media row stays |
| Recovery after a tool exception, unbounded | 3 complete and 1 interrupted snapshot, 148 KiB; `charge` left `started`; `lookup` completed; 7 messages settled, 9 at the interrupted frontier |
| Recovery after a tool exception, `max_snapshots_per_run=2` | 1 complete and 1 interrupted snapshot, 140 KiB; the same effects and histories |
| Recovery after the process exits, unbounded | 3 complete snapshots, 140 KiB; `charge` left `started`; `lookup` completed; 7 messages settled and 7 at the frontier |
| Recovery after the process exits, `max_snapshots_per_run=2` | 2 complete snapshots, 128 KiB; the same effects and histories |

A process that exits leaves no interrupted snapshot: the two messages after the last
settled step exist only when `on_run_error` gets to save them. The bound counts every
snapshot. The SQLite store writes the new snapshot and its message references, then
prunes, so after a tool exception the interrupted snapshot takes one of the two slots.

## The comparison, axis by axis

**Storage volume.** Without images, the Harness file is larger than our checkpoints:
it keeps every message, with the instructions on every request, and we keep at most
200 messages without them. With images, ours is larger: the picture is inline in each
conversation's checkpoint, and Harness stores it once for all 20. Our real cost is
write amplification: each turn rewrites the whole checkpoint, so we wrote 12 to 56
times what we keep. The `media` capability's offloading, not measured here, reduces
the image case.

**Revision conflicts.** Both sides refuse a stale writer. Harness raises
`ConversationConflict` on a save whose revision moved. Our `set_summary` writes only
if `guardrail_revision`, `summary_ordinal` and "no unseen transcript rows" still match
(`backend/app/repositories/conversation.py:2594-2636`); a stale writer leaves the old
checkpoint, and the next turn replays the rows it missed. Ours never raises to the
caller, because the transcript stays the authority.

**Shared message lifetimes.** A Harness fork shares the history before the fork
point, and deleting the source removes only what nothing else uses: 60 rows here. Our
fork copies rows into the new conversation (`backend/app/repositories/conversation.py:1596`)
within copy limits (`backend/app/services/conversation.py:476-482`). It carries the
model checkpoint only when that checkpoint ends at or before the fork point
(`backend/app/repositories/conversation.py:1346-1360`), so a mid-history fork starts
from a text replay.

**Media purge.** Harness never deletes externalized media: after every conversation
was deleted, the image's row stayed. Ours ties media to the conversation's prefix and
deletes it with the conversation (`backend/app/services/conversation.py:2546-2584`),
but only on a best-effort basis: the prefix is removed after the commit, and a storage
failure is logged and not retried (`backend/app/services/file_storage.py:74-90`), so a
deleted conversation's objects can remain.
The retention sweep does not do the same; that is filed as
[#4244](https://github.com/vstorm-co/agenticos/issues/4244).

**ACL and tenancy.** Harness's `scope` is a filter on the conversation record, not
isolation: identical messages in two scopes are one row, and its docs say row-level
security on the shared tables would break loads. Our reads go through
`get_conversation`, which checks the organization, then `_may_read` for the owner, a
share, a project grant or a confirmed channel participant
(`backend/app/services/conversation.py:1136-1191`, `:1312-1355`). Adopting the store
would mean keeping those checks in front of it and accepting content shared across
organizations at the storage layer.

## What a crash leaves unsettled

| After a crash | Harness `StepPersistence` | AgenticOS |
|---|---|---|
| The run's status | A run record with events up to the crash | `running` until the reaper marks it `failed` after 120 s without a heartbeat (`backend/app/services/run_reaper.py:54-109`, `backend/app/core/config.py:532`) |
| A tool call in flight | A `started` effect with no end: it may or may not have run | Nothing recorded; the call's row is written only at segment end |
| A gated call | Not distinguished | The approval row holds the exact arguments replayed on approval (`backend/app/db/models/agent_run.py:681`) |
| History to continue from | The newest complete snapshot, or the interrupted frontier on request; a process that exits leaves no interrupted snapshot | The last checkpoint from the previous finished turn. Console chat also has the prompt row, written before the run (`backend/app/services/agent_session.py:2327-2330`); the synchronous API writes the prompt row in the run's `finally` (`backend/app/services/agent_runner.py:11216-11249`), so a process that exits inside a tool leaves no row for the current prompt |
| Media written before the crash | Kept, never collected | Under the conversation's prefix, removed with it on a best-effort basis |

Neither side deduplicates a replayed side effect. Harness says so outright: a tool
with external effects needs its own idempotency key, recorded with
`annotate_tool_effect`. AgenticOS has no ledger to put one in.

## What a migration would require

- **A mapping.** Our model history is one bounded checkpoint plus transcript rows, not
  a log. Conversations would start from the checkpoint and the rows after it, and lose
  whatever the 200-message bound already cut.
- **Threads without a checkpoint.** Project chats, edit-shared chats and shared channel
  rooms replay text and have no model history to move. A private channel DM keeps a
  checkpoint and moves like a console chat. A shared thread can still hold an older
  checkpoint that it may no longer replay, so a backfill has to keep the audience and
  provenance checks (`backend/app/services/conversation.py:667-701`) whether or not a
  checkpoint exists.
- **Tenancy.** Scope set to the organization, with `get_conversation` and `_may_read`
  kept in front, and cross-organization message sharing accepted or the store
  partitioned per organization.
- **Media.** A collector for externalized media, which upstream does not provide, or
  our per-conversation prefix kept.
- **Forks.** Existing forks hold copied rows; they would stay copies.
- **The transaction.** `PostgresConversationStore` can take a caller-owned connection,
  so a save could join our request's transaction. It holds locks on shared histories
  until the transaction ends, which our run path's commits would have to allow for.
- **Rollout.** Dual writes or a backfill with a rollback, an alembic migration for the
  new tables, and a decision on deleting the checkpoint column afterwards.

## Compared with pydantic-deep live forking

pydantic-deep's
[Live Run Forking](https://github.com/vstorm-co/pydantic-deepagents/blob/5896e9dec4ccc7e6a8088d136c04f448fae0b205/docs/advanced/forking.md)
splits one in-flight `agent.run()` into concurrent branches in the same process. Every
branch starts from the parent's history up to the fork point, held in memory. Each writes into its own
overlay of the workspace and has its
own budget, and one winner is kept. Its default state store is in memory, with
checkpoints saved before and after the fork as the way back.

| | Harness `fork` | AgenticOS fork | pydantic-deep live forking |
|---|---|---|---|
| When | Between runs | Between runs, from a chosen message | During a run |
| History | Shared up to the fork point | Copied rows; checkpoint only if it ends at or before the point | The parent's history up to the fork point, in memory |
| Files | Not covered | Not covered | Copy-on-write overlay per branch, the winner's writes flushed |
| After a crash | Persisted entries | Persisted rows | In-memory branches are lost; checkpoints remain if a persistent checkpoint store is configured |

## Conclusion

`ConversationStore` would give AgenticOS deduplicated, conflict-checked model history
and cheap forks, at the cost of a full log in place of a bounded checkpoint, shared
media nobody collects, and tenancy enforced only by our own checks in front of it.
`StepPersistence`'s tool-effect ledger answers the one question our recovery cannot:
which side effects a crashed run may have made. Neither is a drop-in replacement, and
no migration is proposed here.
