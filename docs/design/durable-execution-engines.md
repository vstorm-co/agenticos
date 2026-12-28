# Durable execution engines compared with AgenticOS recovery

This page compares durable execution engines for Pydantic AI agents with how AgenticOS recovers runs today. It
is research for issue #3585. It contains:

- a recovery target;
- a measured experiment with one engine;
- what an adoption would need first.

It changes no product behaviour.

[Harness ConversationStore and StepPersistence compared with AgenticOS](https://github.com/vstorm-co/agenticos/blob/f5623255de98fc5cb841e29d05d877c181b7b881/docs/design/harness-conversation-store.md) (#3583, PR #4246)
covers the history store and the step and effect ledger. This page links to it and doesn't repeat it.

## Scope, versions and how it was measured

The upstream code is read at the installed versions: `pydantic-ai-slim` 2.81.0 and `pydantic-ai-harness` 0.81.0.
The issue cites v2.77.0. The links below pin `v2.81.0`:

- [Durable execution overview](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/durable_execution/overview.md)
- [Temporal](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/durable_execution/temporal.md)
- [DBOS](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/durable_execution/dbos.md)
- [pgtask Durability](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/src/pydantic_ai_harness/pydantic_ai_harness/pgtask/README.md)
- [Step Persistence](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/harness/step-persistence.md)

[pydantic/pydantic-ai#14981](https://github.com/pydantic/pydantic-ai/pull/14981) (merged 2026-11-27) adds
`pydantic_ai_harness.temporal`, `.dbos` and `.prefect` as the import paths for those engines. The engines
themselves are unchanged.

AgenticOS is read on `main` at release 1.127.0.

The experiment ran pgtask 0.6.0 through `PGTaskDurability`:

- on Postgres 16 (`pgvector/pgvector:pg16`) in a throwaway container;
- on one laptop (Apple silicon, Python 3.15);
- with a `FunctionModel`, so no provider was called.

Its code, command and raw output are in [`evals/durable_execution/`](../../evals/durable_execution/README.md). The
workers used a 5-second lease, so the recovery times below are that lease, a worker restart and a poll, not
production numbers.

## The recovery target

AgenticOS already survives a restart in two places. The comparison keeps both:

- **An approval park.** A run that stops for a person stores its message list in `agent_runs.paused_state`
  (`backend/app/db/models/agent_run.py:510`). The gated call's exact arguments are in its approval row
  (`backend/app/db/models/agent_run.py:713`). The continuation claims the parked run before it goes on
  (`backend/app/repositories/agent_run.py:543`), so two deciders can't continue it twice.
- **A queued job.** A job waits in `background_jobs` until a worker claims it. A dead worker's job is taken
  back when its 60-second lease runs out; the rescuer checks every 15 seconds
  (`backend/app/worker/runtime.py:7-16`, `:74-76`).

What has no recovery is **an agent run that is running on a worker when the worker dies**. Two job kinds start
one:

- `RUN_AGENT`, an asynchronous `POST /agents/{id}/run` (`backend/app/worker/jobs.py:1007-1014`);
- `FIRE_TRIGGER`, a trigger fire (`backend/app/worker/jobs.py:897-904`).

Both allow one attempt, and the reason is stated beside them: a second attempt would pay again for the model
calls and repeat the tools' side effects (`backend/app/worker/jobs.py:949-951`, `:859-862`). The run stays
`running` until the stale-run sweep fails it, 120 seconds after its last heartbeat
(`backend/app/core/config.py:531-532`, `backend/app/services/run_reaper.py:54`). The sweep logs that the spend
the run made "is recorded nowhere" (`backend/app/worker/tasks/run_tasks.py:37-39`). The caller sees `failed`.
An API caller can retry the whole request; an idempotency key only protects the queueing
(`backend/app/services/api_runs.py:79-87`, `:135-140`, `:345-358`).

The target, stated so that an engine passes or fails it:

1. The run continues on another worker within one lease and one rescue.
2. No model request that finished before the crash is sent again.
3. A tool call that finished, and whose result was saved, doesn't run again. A tool killed between its effect
   and the save runs again, so its effect repeats unless the tool keys it.
4. An approval wait survives a worker restart, and the run continues once, without asking again.
5. The run's recorded spend counts every request the provider received, once.

Two other cases are outside the target and say so:

- Chat turns run in the API process that streams them (`ChatAgentRunner`, `backend/app/services/agent_chat.py:606`),
  not on a worker. An engine can't recover them until they move onto one.
- `CONTINUE_WEB_CHAT` already gets two attempts, because the continuation claims the parked run before it
  goes on (`backend/app/worker/jobs.py:952-965`).

## The engines

| | pgtask through `PGTaskDurability` | DBOS through `DBOSDurability` | Temporal through `TemporalDurability` |
|---|---|---|---|
| What it needs | Postgres, and workers that are ordinary processes | Postgres or SQLite, run inside the application as a library | A Temporal server with its own database, plus workers |
| Where the state lives | A `pgtask` schema in the same database | DBOS system tables | The Temporal server |
| A step | Each model request, tool call and MCP call, saved as JSON when it finishes | The same, as DBOS steps | The same, as Temporal activities |
| Measured here | Yes: [the experiment](#the-experiment-pgtask) | No. The [2026 task-queue benchmark](../task-queue-benchmark.md#the-job-that-kills-its-worker) ran DBOS 3.3.0 | No: it needs a server, which this research doesn't run |
| Licence | MIT | MIT for the library; [Conductor](../task-queue-benchmark.md#the-job-that-kills-its-worker), which detects dead executors, is licensed separately | MIT for the SDK and the server |

`pydantic_ai.durable_exec` also has
[Prefect](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/durable_execution/prefect.md) and
[Hatchet](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/durable_execution/hatchet.md) integrations.
Hatchet needs its own server, as Temporal does. Prefect orchestrates in the client and needs a server for
scheduling and monitoring. This page doesn't examine either further.

pgtask was the engine to measure, for three reasons:

- it needs nothing but the Postgres AgenticOS already runs;
- it ships with the Harness version the backend already depends on;
- the benchmark didn't cover it.

For DBOS the benchmark found the outcome that matters here. A worker that died holding three jobs and came back
as a new container left them `PENDING` under the old executor's id 120 seconds later. Only Conductor detects
that ([Task queue benchmark](../task-queue-benchmark.md#the-job-that-kills-its-worker)).

## The experiment: pgtask

Each scenario ran one task and killed the worker at a named point: SIGKILL, on the first attempt. A fresh
worker then took the task. Rows written by the model and the tools to tables in the same database count what
really happened.

| Scenario | Model requests sent (1 / 2 / 3) | Effects | Result | Settled after the death |
|---|---|---|---|---|
| Uninterrupted | 1 / 1 / 1 | `lookup` 1, `charge` 1 | `succeeded`, 3 requests in its usage | — |
| Crash inside request 2, after `lookup` finished | 1 / **2** / 1 | `lookup` 1, `charge` 1 | `succeeded`, 3 requests in its usage | 5.2 s |
| Crash after `charge`'s effect, no key | 1 / 1 | `charge` **2** | `succeeded` | 6.8 s |
| Crash after `charge`'s effect, keyed on `ctx.tool_call_id` | 1 / 1 | `charge` 1 | `succeeded` | 6.8 s |
| Approval wait, worker killed while waiting | 1 / 1 | `refund` 1, asked once | `waiting`, then `succeeded` | — |
| `lookup` renamed on the restarted worker | 1 / 2 / 1 | `lookup` 1, `charge` 1 | `succeeded`, but the model saw `lookup: retried` | 6.8 s |

**Finished work was not repeated.** The request that finished before the crash and the tool that finished
before it were replayed from their saved steps. The request the worker died inside was sent again, which is
the one repeat a crash can't avoid.

**The tool's effect repeated unless the tool keyed it.** The effect happened, then the worker died before the
step was saved, so the retry ran the tool again. The key held because the replayed model response carried the
same `tool_call_id`. Upstream says the same: write tools so that running them twice does no harm
([pgtask Durability](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/src/pydantic_ai_harness/pydantic_ai_harness/pgtask/README.md#rules)).

**An approval wait held no worker and survived the restart.** While the person had not decided, the task was
`waiting`: no worker held it. The killed worker's replacement continued it once the token was resolved. The
handler that asks for a decision ran once, and the approved tool ran once.

**A renamed tool changed the run instead of failing it.** The replayed model response named `lookup`, which the
new worker no longer had. The model got an unknown-tool retry in place of the result, and went on with a
different history: 184 input tokens against 162. Step names are compatibility data, as upstream warns: don't
rename an agent or toolset while its tasks run.

**A task for a newer handler version waited.** With only version 1 workers running, a version 2 task stayed
`pending`. It was neither claimed by the wrong code nor failed.

**Cancellation worked in both states.**

- A task waiting for approval became `cancelled` and ran nothing more.
- A task inside a running tool became `cancelled` at once. The tool's effect, due 5 seconds later, never
  happened.

**What it stores.** The uninterrupted run kept 5 checkpoints (3 model requests and 2 tool calls) in 3,168 bytes;
the approval run kept 6. pgtask's migration added:

- 14 tables and 16 views in a `pgtask` schema;
- its migration ledger as `public._sqlx_migrations`.

Building the probe's worker took 1.6 seconds, most of it importing Pydantic AI.

**What the usage says.** A run that crashed inside request 2 reported 3 requests and the same tokens as the
uninterrupted one. The provider received 4. A replayed response counts once in the run's usage, and the request
lost with the dead worker counts nowhere. A ledger built from usage would under-count by the requests the dead
attempt was inside.

## The axes the issue names

**Operational load.**

- pgtask: one schema in the existing database and ordinary worker processes. No new service.
- DBOS: the same, but recovering a dead executor's work after a redeploy needs Conductor.
- Temporal: a server and its database, which the deployment would run, upgrade and back up.

**Worker and run versioning.**

- AgenticOS:
  - A run is pinned to the published agent version it started on (`backend/app/db/models/agent_run.py:274`).
  - A worker reads job payloads that older replicas wrote (`backend/app/repositories/background_job.py:213-215`).
  - A run that ends doesn't replay, so nothing else carries over.
- pgtask:
  - A task is pinned to a `handler_version`, and only a worker registering that version claims it.
  - Inside a version, the step sequence must stay the same. The renamed tool above shows what happens if it
    doesn't.
- DBOS: it recovers a workflow only on the application version it started on.
- Temporal: worker versioning or patches.

On every engine, upgrading Pydantic AI can change the step sequence of runs already in flight. Upstream notes
such changes per release
([Temporal](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/docs/durable_execution/temporal.md),
[pgtask](https://github.com/pydantic/pydantic-ai/blob/v2.81.0/src/pydantic_ai_harness/pydantic_ai_harness/pgtask/README.md#waiting-for-approvals-and-answers)).
A deploy would have to drain in-flight runs, or keep the old handler version until they finish.

**Retries.**

- AgenticOS spends an attempt when a job is claimed, so a job that kills its worker can't loop
  (`backend/app/repositories/background_job.py:165-172`, `backend/app/worker/jobs.py:8-12`).
- pgtask retries the whole task. Its `attempt` counts claims: each crash in the experiment added one, and so
  did the resume after the approval wait. A run that failed or lost its lease counts against `max_attempts`
  (5 by default); a resume after a wait doesn't.
- So a run that keeps killing its worker, as one that runs out of memory does, runs up to 5 times, and
  each retry sends again the model request it died inside. Retrying a run is safe only because its finished
  steps replay.
- An error a retry can't fix, such as `UsageLimitExceeded`, is saved and raised again on every attempt; pgtask
  can't skip the remaining attempts.

**Cancellation.**

- AgenticOS cancels a queued job and nothing else (`backend/app/services/background_jobs.py:260-276`). A running
  chat turn is stopped through its live turn (`backend/app/services/live_turn.py:240`), and a parked run is
  cancelled on its own (`backend/app/services/agent_runner.py:10289`).
- pgtask cancels a pending, waiting or running task, as measured above.

**External effects.**

- No engine deduplicates an effect a tool made just before the crash. Each tool with an external effect needs
  its own key. The key has to come from something that replays, such as the tool call's id.
- AgenticOS has no list of which tools make external effects. #3583's page covers the effect ledger
  `StepPersistence` would add.

## Before recommending an engine

**Migration.**

- pgtask creates its schema with its own `migrate()` and records it in `public._sqlx_migrations`, outside
  Alembic. Adopting it needs a decision:
  - call `migrate()` from an Alembic revision;
  - or keep the schema out of `make db-check` deliberately.
- Its transactional enqueue, `Client.enqueue_on`, builds psycopg `Jsonb` values. A run queued in a request's
  SQLAlchemy and asyncpg transaction, as `app.services.background_jobs.enqueue` does today, would need an
  adapter or a second connection.

**Approvals.**

- The approval row stays the authority: who may decide, the audit entry, and the arguments replayed on approval.
- pgtask ends a wait with a signal that names the task and a key stored in the task's steps. Anyone who can
  write to the pgtask schema can end a wait without our approval endpoint, as upstream says.
- So the schema needs the same protection as `background_jobs`. The only code that signals must be the approval
  service, after it has authorized the decision.
- A wait on a worker is also a second place a decision lives, beside the approval row. The two have to agree on
  expiry, cancellation and the organization's audit.

**Cost accounting.**

- The budget capability books spend per model request into an in-memory ledger
  (`backend/app/agents/capabilities/budget/_capability.py:395`, `:1271-1310`).
- After a replay, that ledger holds the replayed responses and the live ones, and the experiment shows the run's
  usage does the same. The request the dead attempt was inside is lost from both.
- Spend has to be booked durably per request, before the response is used, or the dead attempt's spend stays
  recorded nowhere, as it is today. The budget check before each request has to see that booked spend, or a
  retried run could pass its cap.

**Tenancy.**

- pgtask's tables have no organization column. Per-organization fairness, pausing a kind for one organization,
  and the admin's background-jobs page all read `background_jobs` today.
- An engine's tasks need the same scope, or a mapping from each task to its job row.

**Chat turns.**

- Chat turns would have to run on a worker, with their stream relayed, before any engine could recover them.

## Recommendation

**Don't adopt an engine now.** The experiment shows pgtask meets targets 1 to 4 on Postgres alone:

- finished requests and tool calls aren't repeated;
- an approval wait survives a restart without holding a worker;
- recovery takes one lease.

It doesn't meet target 5. A run's usage after a replay leaves out the request the dead worker was inside.
Meeting it is AgenticOS work, not an engine feature.

The prerequisites above are each larger than the gain for the two job kinds the target covers:

- durable per-request spend;
- an approval path that keeps our rows authoritative;
- the queue's tables in our migration chain and tenant scope;
- idempotency keys on every tool with an external effect.

If those prerequisites are taken on for other reasons, pgtask is the engine to try first:

- on `RUN_AGENT` and `FIRE_TRIGGER`;
- with the attempt limit raised only for runs whose tools all key their effects.

No follow-up issue is filed. Nothing here is unblocked by work that is ready to start.
