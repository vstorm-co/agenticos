"""The agent and the pgtask worker the crash-recovery experiment runs.

One agent, `durable_probe`, runs inside a pgtask task with `PGTaskDurability`. Its model
is a `FunctionModel` that plays a fixed script per scenario, so no provider is called.
Every model request and every tool's external effect is written to a table in the same
database before anything else happens, because the worker that made it may be killed a
moment later and only the database outlives it.

A crash is the worker process killing itself with SIGKILL at a chosen point, on the
task's first attempt only, so the retry runs through. `run.py` drives the scenarios and
reads the tables; this module is also the worker process it starts:

    uv run python probe.py worker --dsn postgresql://... [--renamed] [--handler-version N]
"""

import argparse
import asyncio
import os
import signal
from collections.abc import Sequence
from typing import Any

import asyncpg
from pgtask import Task, TaskRegistry, Worker, get_current_task
from pydantic_ai import Agent, RunContext
from pydantic_ai.capabilities import HandleDeferredToolCalls
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai_harness.pgtask import PGTaskDurability

QUEUE = "durable-probe"
TASK = "probe"

SCHEMA = """
CREATE TABLE IF NOT EXISTS probe_model_calls (
    id bigserial PRIMARY KEY,
    run_key text NOT NULL,
    request_no int NOT NULL,
    attempt int NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS probe_effects (
    id bigserial PRIMARY KEY,
    run_key text NOT NULL,
    tool text NOT NULL,
    effect_key text UNIQUE,
    attempt int NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS probe_approval_asks (
    id bigserial PRIMARY KEY,
    run_key text NOT NULL,
    token text NOT NULL,
    tool_call_ids text[] NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);
"""

SCRIPTS: dict[str, Sequence[str]] = {
    "replay": ("lookup", "charge"),
    "effect": ("charge",),
    "approval": ("refund",),
    "rename": ("lookup", "charge"),
    "slow": ("wait_a_while",),
}
"""The tools each scenario's model calls, one per request, before it answers."""


def _attempt() -> int:
    task = get_current_task()
    return 0 if task is None else task.attempt


def _payload() -> dict[str, Any]:
    task = get_current_task()
    assert task is not None, "the probe runs only inside a pgtask task"
    assert isinstance(task.payload, dict)
    return task.payload


def _die_here(point: str) -> None:
    """Kill this worker at `point` on the first attempt, as a process lost mid-run would."""
    if _payload().get("crash_at") == point and _attempt() == 1:
        os.kill(os.getpid(), signal.SIGKILL)


async def _record(query: str, *params: object) -> None:
    conn = await asyncpg.connect(_payload()["dsn"])
    try:
        await conn.execute(query, *params)
    finally:
        await conn.close()


def _returns(messages: list[ModelMessage]) -> int:
    return sum(isinstance(part, ToolReturnPart) for message in messages for part in message.parts)


async def _scripted(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
    payload = _payload()
    done = _returns(messages)
    await _record(
        "INSERT INTO probe_model_calls (run_key, request_no, attempt) VALUES ($1, $2, $3)",
        payload["run_key"],
        done + 1,
        _attempt(),
    )
    _die_here(f"model:{done + 1}")
    script = SCRIPTS[payload["scenario"]]
    if done < len(script):
        return ModelResponse(parts=[ToolCallPart(_tool_name(script[done]), {})])
    return ModelResponse(parts=[TextPart(f"done after {done} tool calls")])


def _tool_name(name: str) -> str:
    return f"{name}_v2" if os.environ.get("PROBE_RENAMED") and name == "lookup" else name


async def _effect(ctx: RunContext[None], tool: str) -> str:
    payload = _payload()
    keyed = payload.get("keyed", False)
    effect_key = f"{payload['run_key']}:{ctx.tool_call_id}" if keyed else None
    await _record(
        "INSERT INTO probe_effects (run_key, tool, effect_key, attempt) VALUES ($1, $2, $3, $4)"
        " ON CONFLICT (effect_key) DO NOTHING",
        payload["run_key"],
        tool,
        effect_key,
        _attempt(),
    )
    _die_here(f"after:{tool}")
    return f"{tool} done"


def _toolset() -> FunctionToolset[None]:
    tools = FunctionToolset[None](id="probe")

    lookup_name = _tool_name("lookup")

    @tools.tool(name=lookup_name)
    async def lookup(ctx: RunContext[None]) -> str:
        """Read something; recorded as an effect so a repeat is visible."""
        return await _effect(ctx, lookup_name)

    @tools.tool
    async def charge(ctx: RunContext[None]) -> str:
        """An external effect that must happen once."""
        return await _effect(ctx, "charge")

    @tools.tool(requires_approval=True)
    async def refund(ctx: RunContext[None]) -> str:
        """An external effect a person approves first."""
        return await _effect(ctx, "refund")

    @tools.tool
    async def wait_a_while(ctx: RunContext[None]) -> str:
        """Hold the task open long enough to cancel it while it runs."""
        await asyncio.sleep(_payload().get("hold_seconds", 5))
        return await _effect(ctx, "wait_a_while")

    return tools


async def _hand_on(ctx: RunContext[None], requests: DeferredToolRequests, token: str) -> None:
    """Record the approval request where a person's console would read it, and wait."""
    await _record(
        "INSERT INTO probe_approval_asks (run_key, token, tool_call_ids) VALUES ($1, $2, $3)",
        _payload()["run_key"],
        token,
        [call.tool_call_id for call in requests.approvals],
    )


def build_agent() -> Agent[None, str]:
    """The probe agent, as a worker builds it at start-up."""
    return Agent(
        FunctionModel(_scripted),
        name="durable_probe",
        toolsets=[_toolset()],
        capabilities=[PGTaskDurability(), HandleDeferredToolCalls(_hand_on)],
    )


def build_registry(*, handler_version: int = 1) -> TaskRegistry:
    """The queue's one task: run the probe agent once and report what it saw."""
    registry = TaskRegistry(queue_name=QUEUE)
    agent = build_agent()

    @registry.task(TASK, handler_version=handler_version, retry_delay=0.2)
    async def probe(task: Task, payload: dict[str, Any]) -> dict[str, Any]:
        result = await agent.run(f"scenario {payload['scenario']}")
        usage = result.usage
        return {
            "output": result.output,
            "attempt": task.attempt,
            "requests": usage.requests,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "tool_calls": usage.tool_calls,
            "tool_returns": [
                f"{part.tool_name}: {part.outcome}"
                for message in result.all_messages()
                for part in message.parts
                if isinstance(part, ToolReturnPart)
            ],
        }

    return registry


async def prepare(dsn: str) -> None:
    """Create the probe's own tables beside pgtask's."""
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(SCHEMA)
    finally:
        await conn.close()


async def _work(dsn: str, *, handler_version: int) -> None:
    worker = Worker(
        dsn,
        build_registry(handler_version=handler_version),
        concurrency=4,
        poll_interval=0.5,
        lease_duration=5.0,
        retention_enabled=False,
        shutdown_grace=1.0,
    )
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, worker.shutdown)
    await worker.run()


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    work = sub.add_parser("worker")
    work.add_argument("--dsn", required=True)
    work.add_argument("--renamed", action="store_true")
    work.add_argument("--handler-version", type=int, default=1)
    args = parser.parse_args()
    if args.renamed:
        os.environ["PROBE_RENAMED"] = "1"
    asyncio.run(_work(args.dsn, handler_version=args.handler_version))


if __name__ == "__main__":
    main()
