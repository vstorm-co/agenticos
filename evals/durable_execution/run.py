"""Run the crash-recovery scenarios against a pgtask database and print what each left.

Each scenario enqueues one probe task, kills the worker running it at a chosen point
(`probe.py` kills itself; the approval scenario's worker is killed from here while the
task waits), starts a fresh worker and reads the probe's tables once the task settles.
`run.sh` starts the Postgres this needs and removes it afterwards.

    uv run python run.py --dsn postgresql://postgres:postgres@localhost:55485/postgres
"""

import argparse
import asyncio
import json
import subprocess
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import asyncpg
from pgtask import Client, EnqueueRequest, TaskHandle, TaskResult
from probe import QUEUE, TASK, prepare
from pydantic_ai.tools import DeferredToolResults
from pydantic_ai_harness.pgtask import resolve_external_event

HERE = Path(__file__).resolve().parent
SETTLED = {"succeeded", "failed", "cancelled"}


@dataclass
class Workers:
    """The worker processes this run started, so it stops them and only them."""

    dsn: str
    logs: Path
    running: list[subprocess.Popen[bytes]] = field(default_factory=list)
    started: int = 0

    def start(self, *, renamed: bool = False, handler_version: int = 1) -> subprocess.Popen[bytes]:
        self.started += 1
        args = [sys.executable, str(HERE / "probe.py"), "worker", "--dsn", self.dsn]
        if renamed:
            args.append("--renamed")
        args += ["--handler-version", str(handler_version)]
        log = (self.logs / f"worker-{self.started}.log").open("wb")
        process = subprocess.Popen(args, cwd=HERE, stdout=log, stderr=subprocess.STDOUT)  # noqa: S603 - this experiment's own worker script
        self.running.append(process)
        return process

    def stop_all(self) -> None:
        for process in self.running:
            if process.poll() is None:
                process.terminate()
        for process in self.running:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        self.running.clear()


async def _rows(dsn: str, query: str, *params: object) -> list[tuple[Any, ...]]:
    conn = await asyncpg.connect(dsn)
    try:
        return [tuple(row) for row in await conn.fetch(query, *params)]
    finally:
        await conn.close()


async def _settle(
    handle: TaskHandle[Any],
    workers: Workers,
    worker: subprocess.Popen[bytes],
    *,
    timeout: float = 90.0,
    restart: Callable[[], subprocess.Popen[bytes]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Wait for the task to settle, starting a fresh worker whenever the current one dies."""
    deadline = time.monotonic() + timeout
    died_at: float | None = None
    recovered_in: float | None = None
    while time.monotonic() < deadline:
        result = await handle.inspect()
        if result is not None and result.state in SETTLED:
            if died_at is not None:
                recovered_in = round(time.monotonic() - died_at, 2)
            return (
                {"state": result.state, "result": result.result, "error": result.error},
                {"worker_deaths": workers.started - 1, "settled_after_death_s": recovered_in},
            )
        if worker.poll() is not None:
            died_at = died_at or time.monotonic()
            worker = (restart or workers.start)()
        await asyncio.sleep(0.2)
    raise TimeoutError(f"task {handle} did not settle in {timeout} s")


async def _enqueue(
    client: Client, dsn: str, scenario: str, **extra: Any
) -> tuple[str, TaskHandle[Any]]:
    run_key = f"{scenario}-{uuid.uuid4().hex[:8]}"
    payload = {"scenario": scenario, "run_key": run_key, "dsn": dsn, **extra}
    handler_version = int(extra.pop("handler_version", 1))
    handle = await client.enqueue(
        EnqueueRequest(
            task_name=TASK,
            payload=payload,
            queue_name=QUEUE,
            max_attempts=3,
            handler_version=handler_version,
        )
    )
    return run_key, handle


async def _counts(dsn: str, run_key: str, task_id: str | None = None) -> dict[str, Any]:
    calls = await _rows(
        dsn,
        "SELECT request_no, count(*) FROM probe_model_calls WHERE run_key = $1 GROUP BY 1 ORDER BY 1",
        run_key,
    )
    effects = await _rows(
        dsn,
        "SELECT tool, count(*) FROM probe_effects WHERE run_key = $1 GROUP BY 1 ORDER BY 1",
        run_key,
    )
    asks = await _rows(dsn, "SELECT count(*) FROM probe_approval_asks WHERE run_key = $1", run_key)
    stored: dict[str, Any] = {}
    if task_id is not None:
        ((rows, size),) = await _rows(
            dsn,
            "SELECT count(*), coalesce(sum(octet_length(value::text)), 0)"
            " FROM pgtask.checkpoints WHERE task_id = $1::uuid",
            task_id,
        )
        attempts = await _rows(
            dsn, "SELECT count(*) FROM pgtask.attempts WHERE task_id = $1::uuid", task_id
        )
        stored = {"checkpoint_rows": rows, "checkpoint_bytes": size, "attempt_rows": attempts[0][0]}
    return {
        **stored,
        "model_requests_sent": {f"request {n}": c for n, c in calls},
        "effects": dict(effects),
        "approval_asks": asks[0][0],
    }


async def _plain(
    client: Client, workers: Workers, dsn: str, scenario: str, **extra: Any
) -> dict[str, Any]:
    run_key, handle = await _enqueue(client, dsn, scenario, **extra)
    workers.started = 0
    worker = workers.start()
    outcome, recovery = await _settle(handle, workers, worker)
    workers.stop_all()
    return {**outcome, **recovery, **await _counts(dsn, run_key, handle.id)}


async def _wait_for(check: Callable[[], Awaitable[bool]], timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if await check():
            return
        await asyncio.sleep(0.2)
    raise TimeoutError("condition not met")


async def _parked(handle: TaskHandle[Any]) -> TaskResult[Any]:
    """Wait until the task is parked on its signal, not merely past the handler that asks."""
    parked: TaskResult[Any] | None = None

    async def waiting() -> bool:
        nonlocal parked
        parked = await handle.inspect()
        return parked is not None and parked.state == "waiting"

    await _wait_for(waiting)
    assert parked is not None
    return parked


async def _approval(client: Client, workers: Workers, dsn: str) -> dict[str, Any]:
    run_key, handle = await _enqueue(client, dsn, "approval")
    workers.started = 0
    worker = workers.start()

    waiting = await _parked(handle)
    worker.kill()
    worker.wait()
    fresh = workers.start()
    ((token, call_ids),) = await _rows(
        dsn, "SELECT token, tool_call_ids FROM probe_approval_asks WHERE run_key = $1", run_key
    )
    await resolve_external_event(
        client, token, DeferredToolResults(approvals=dict.fromkeys(call_ids, True))
    )
    outcome, recovery = await _settle(handle, workers, fresh)
    workers.stop_all()
    return {
        "state_while_waiting": waiting.state,
        **outcome,
        **recovery,
        **await _counts(dsn, run_key, handle.id),
    }


async def _renamed(client: Client, workers: Workers, dsn: str) -> dict[str, Any]:
    run_key, handle = await _enqueue(client, dsn, "rename", crash_at="model:2")
    workers.started = 0
    worker = workers.start()
    outcome, recovery = await _settle(
        handle, workers, worker, restart=lambda: workers.start(renamed=True)
    )
    workers.stop_all()
    return {**outcome, **recovery, **await _counts(dsn, run_key, handle.id)}


async def _wrong_version(client: Client, workers: Workers, dsn: str) -> dict[str, Any]:
    _, handle = await _enqueue(client, dsn, "replay", handler_version=2)
    workers.started = 0
    workers.start()
    await asyncio.sleep(5)
    seen = await handle.inspect()
    cancelled = await handle.cancel()
    workers.stop_all()
    return {
        "state_after_5s_with_only_v1_workers": None if seen is None else seen.state,
        "cancelled": cancelled,
    }


async def _cancel_waiting(client: Client, workers: Workers, dsn: str) -> dict[str, Any]:
    run_key, handle = await _enqueue(client, dsn, "approval")
    workers.started = 0
    workers.start()

    await _parked(handle)
    cancelled = await handle.cancel()
    await asyncio.sleep(2)
    after = await handle.inspect()
    workers.stop_all()
    return {
        "cancelled": cancelled,
        "state": None if after is None else after.state,
        **await _counts(dsn, run_key, handle.id),
    }


async def _cancel_running(client: Client, workers: Workers, dsn: str) -> dict[str, Any]:
    run_key, handle = await _enqueue(client, dsn, "slow", hold_seconds=6)
    workers.started = 0
    workers.start()

    async def holding() -> bool:
        calls = await _rows(dsn, "SELECT 1 FROM probe_model_calls WHERE run_key = $1", run_key)
        return bool(calls)

    await _wait_for(holding)
    await asyncio.sleep(1)
    cancelled = await handle.cancel()
    state_at_cancel = await handle.inspect()
    await asyncio.sleep(8)
    after = await handle.inspect()
    workers.stop_all()
    return {
        "cancelled": cancelled,
        "state_right_after_cancel": None if state_at_cancel is None else state_at_cancel.state,
        "state_8s_later": None if after is None else after.state,
        **await _counts(dsn, run_key, handle.id),
    }


async def _footprint(dsn: str) -> dict[str, Any]:
    tables = await _rows(
        dsn,
        "SELECT table_schema, table_name, table_type FROM information_schema.tables"
        " WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"
        " AND table_name NOT LIKE 'probe_%' ORDER BY 1, 2",
    )
    return {
        "base_tables": [
            f"{schema}.{name}" for schema, name, kind in tables if kind == "BASE TABLE"
        ],
        "views": len([name for _, name, kind in tables if kind == "VIEW"]),
    }


async def main(dsn: str, logs: Path) -> dict[str, Any]:
    logs.mkdir(parents=True, exist_ok=True)
    client = await Client.connect(dsn)
    await client.migrate()
    await prepare(dsn)
    workers = Workers(dsn, logs)
    began_import = time.monotonic()
    building = await asyncio.create_subprocess_exec(
        sys.executable, "-c", "import probe; probe.build_registry()", cwd=HERE
    )
    if await building.wait() != 0:
        raise RuntimeError("the probe worker could not be built")
    import_seconds = round(time.monotonic() - began_import, 2)
    report: dict[str, Any] = {"worker_import_and_build_s": import_seconds}
    try:
        report["1_uninterrupted"] = await _plain(client, workers, dsn, "replay")
        report["1_crash_before_second_request"] = await _plain(
            client, workers, dsn, "replay", crash_at="model:2"
        )
        report["2_effect_without_key"] = await _plain(
            client, workers, dsn, "effect", crash_at="after:charge"
        )
        report["2_effect_with_key"] = await _plain(
            client, workers, dsn, "effect", crash_at="after:charge", keyed=True
        )
        report["3_approval_across_restart"] = await _approval(client, workers, dsn)
        report["4_tool_renamed_between_attempts"] = await _renamed(client, workers, dsn)
        report["4_task_for_a_newer_handler_version"] = await _wrong_version(client, workers, dsn)
        report["5_cancel_while_waiting"] = await _cancel_waiting(client, workers, dsn)
        report["5_cancel_while_running"] = await _cancel_running(client, workers, dsn)
        report["7_footprint"] = await _footprint(dsn)
    finally:
        workers.stop_all()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--logs", type=Path, default=HERE / ".logs")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(main(args.dsn, args.logs)), indent=2, default=str))
