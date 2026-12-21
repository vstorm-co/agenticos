# Durable execution: a pgtask crash-recovery experiment

This experiment checks what an agent run on [pgtask](https://github.com/Kludex/pgtask) does when its worker
dies. It runs pgtask through Pydantic AI Harness's `PGTaskDurability`. The findings are in
[Durable execution engines compared with AgenticOS recovery](../../docs/design/durable-execution-engines.md).

It is not part of the backend. It has its own `pyproject.toml` and `uv.lock`, nothing in `backend/` imports it,
and it calls no model provider: the agent's model is a `FunctionModel` that plays a fixed script.

## Versions

Pinned in `pyproject.toml` and locked in `uv.lock`:

- `pydantic-ai-slim` 2.81.0 and `pydantic-ai-harness[pgtask]` 0.81.0, the versions the backend runs;
- `pgtask` 0.6.0, from the lock;
- `asyncpg` 0.32.0, for the probe's own tables.

Postgres is `pgvector/pgvector:pg16`, the image `docker-compose.yml` uses.

## Run it

You need Docker and uv.

```bash
./evals/durable_execution/run.sh
```

`run.sh` starts a Postgres container named `agenticos-3585-durable-pg` on `127.0.0.1:55485`. It runs `run.py`
against that database and prints the results as JSON. When the script exits, it removes that container,
whether the run passed or failed.

You can change three settings with environment variables:

- `PROBE_CONTAINER`: the container name;
- `PROBE_PORT`: the host port;
- `PROBE_IMAGE`: the Postgres image.

The workers' logs go to `.logs/`, which git ignores. `results.json` is the output of the run the design page
reports.

## What it does

`probe.py` defines one agent, `durable_probe`, and the pgtask task that runs it. A worker is a separate process
(`probe.py worker`), so killing it is the same as losing a process.

Each model request writes a row to `probe_model_calls` before it answers. Each tool writes its external effect
to `probe_effects` before it returns. Both tables are in the same database, so they outlive the worker. A crash
is the worker killing itself with SIGKILL at a named point. This happens on the task's first attempt only, so
the retry can finish.

`run.py` enqueues one task per scenario. When a worker dies, it starts a fresh one. When the task settles, it
reads the tables.

| Scenario | What happens |
|---|---|
| `1_uninterrupted` | The reference run: three model requests and two tool calls |
| `1_crash_before_second_request` | The worker dies inside the second model request, after the first tool finished |
| `2_effect_without_key`, `2_effect_with_key` | The worker dies after a tool's effect and before its step is saved. The effect has no key in the first run. In the second, it is keyed on the run and `ctx.tool_call_id` |
| `3_approval_across_restart` | A tool waits for approval through `HandleDeferredToolCalls` with a resume token. The worker is killed while the task waits, and a fresh worker continues once the token is resolved |
| `4_tool_renamed_between_attempts` | The worker restarted after the crash has the tool under a new name |
| `4_task_for_a_newer_handler_version` | A task for handler version 2, with only version 1 workers running |
| `5_cancel_while_waiting`, `5_cancel_while_running` | Cancellation of a task waiting for approval, and of one inside a running tool |
| `7_footprint` | The tables and views pgtask's migration adds |

Each scenario also reports:

- the checkpoint rows and bytes, and the attempts pgtask kept;
- the usage the run's result reported;
- the tool results the model saw.

The workers use a 5-second lease and a half-second poll, which keeps the run short. pgtask's defaults are
30 seconds for both.
