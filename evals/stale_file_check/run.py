"""Time the stale project file check against a stored and a sandboxd project.

Run from `backend/` by `run.sh`, which starts the database and the sandbox
service this needs and removes them afterwards. Nothing here calls a model: the
cost measured is `RunProjectWorkspace.stale_shared_files()`, the call
`StaleProjectFiles.before_model_request` makes before every model request.
"""

import argparse
import asyncio
import json
import os
import platform
import resource
import statistics
import sys
import time
import tracemalloc
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import SecretStr
from pydantic_ai.workspaces import Workspace, WorkspaceRef
from pydantic_ai_backends import StateBackend
from pydantic_ai_backends.workspaces import StateWorkspaceBackend
from sqlalchemy import event

from app.agents.audience import RunAudience
from app.agents.capabilities.sandbox._stale import STALE_CHECKED_BYTES
from app.core.config import settings
from app.core.permissions import AuthContext
from app.core.secret_kinds import ApiKeySecret
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.project import Project
from app.db.models.user import User
from app.db.session import (
    claim_pooled_engines,
    engine,
    get_db_context,
    release_pooled_engines,
)
from app.repositories import agent_workspace as workspace_repo
from app.schemas.sandbox_connection import SandboxConnectionCreate
from app.services.authz import PrincipalService
from app.services.run_project_workspace import RunProjectWorkspace
from app.services.sandbox_connection import SandboxConnectionService

Backend = Literal["state", "service"]
SCOPES = frozenset({"projects:read", "projects:write"})
MAX_LOAD = 6.0
MAX_P95_SPREAD = 0.25
MAX_REPEATS = 5


@dataclass(frozen=True)
class Case:
    """One project arrangement whose check is timed."""

    name: str
    backend: Backend
    files: int
    file_bytes: int
    changed: bool = False
    untracked_bytes: int = 0
    untracked_files: int = 0


@dataclass
class Result:
    """The timings of one case, in milliseconds per check."""

    case: Case
    series: list[dict[str, float]] = field(default_factory=list)
    p95_spread: tuple[float, float] = (0.0, 0.0)
    repeated: list[dict[str, float]] = field(default_factory=list)
    pooled: dict[str, float] = field(default_factory=dict)
    traced_peak_kib: float | None = None
    max_rss_growth_mib: float | None = None
    repository_ms: dict[str, float] | None = None
    plans: list[dict[str, float]] | None = None


def _summary(samples: list[float]) -> dict[str, float]:
    cuts = statistics.quantiles(samples, n=100, method="inclusive")
    return {
        "p50": round(statistics.median(samples), 3),
        "p95": round(cuts[94], 3),
        "p99": round(cuts[98], 3),
        "max": round(max(samples), 3),
    }


def _busy(summary: dict[str, float]) -> bool:
    return max(summary["load_start"], summary["load_end"]) > MAX_LOAD


def _loads(result: Result) -> list[float]:
    return [summary[key] for summary in result.series for key in ("load_start", "load_end")]


def _max_rss_mib() -> float:
    """The process's peak resident set so far; macOS reports bytes, Linux KiB."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 1024 / 1024 if sys.platform == "darwin" else peak / 1024


async def _explained(call: Callable[[], Awaitable[None]]) -> list[dict[str, float]]:
    """What Postgres did for each statement `call` sends: time and the blocks it touched."""
    statements: list[tuple[str, object]] = []

    def capture(*args: object) -> None:
        statements.append((str(args[2]), args[3]))

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        await call()
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", capture)
    plans: list[dict[str, float]] = []
    async with engine.connect() as connection:
        for statement, parameters in statements:
            explained = await connection.exec_driver_sql(
                f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {statement}", parameters
            )
            plan = explained.scalar_one()[0]
            top = plan["Plan"]
            plans.append(
                {
                    "execution_ms": round(plan["Execution Time"], 3),
                    "shared_hit_blocks": top.get("Shared Hit Blocks", 0),
                    "shared_read_blocks": top.get("Shared Read Blocks", 0),
                }
            )
    return plans


def _document_workspace() -> Workspace:
    """An empty run-local workspace, as a run without its own sandbox gets."""
    backend = StateWorkspaceBackend(
        {"run": StateBackend()}, ref=WorkspaceRef(provider="state", id="run")
    )
    return Workspace(backend)


async def _owner(sandboxd_url: str | None) -> tuple[AuthContext, UUID | None]:
    """A fresh organization and its owner; with a sandbox service, its default connection."""
    async with get_db_context() as db:
        user = User(id=uuid4(), email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
        db.add(user)
        await db.flush()
        org = Organization(
            id=uuid4(), name="Stale check", slug=str(uuid4()), created_by_user_id=user.id
        )
        db.add(org)
        await db.flush()
        db.add(
            OrganizationMember(id=uuid4(), organization_id=org.id, user_id=user.id, role="owner")
        )
        await db.flush()
        connection_id = None
        if sandboxd_url is not None:
            owner = PrincipalService(db).for_provisioning_owner(
                organization_id=org.id, owner_id=user.id
            )
            service = SandboxConnectionService(db)
            secret = await service.secrets.create(
                owner,
                name="Stale check sandboxd",
                value=ApiKeySecret(api_key=SecretStr(settings.SANDBOXD_TOKEN)),
                purpose="sandboxd",
                endpoints=[sandboxd_url],
            )
            connection = await service.create(
                owner,
                SandboxConnectionCreate(
                    name="Stale check",
                    kind="docker",
                    base_url=sandboxd_url,
                    secret_id=secret.id,
                    is_default=True,
                ),
            )
            connection_id = connection.id
        await db.commit()
    return AuthContext(user_id=user.id, organization_id=org.id, role="owner"), connection_id


async def _project(ctx: AuthContext, backend: Backend, connection_id: UUID | None) -> UUID:
    async with get_db_context() as db:
        project = Project(
            id=uuid4(),
            organization_id=ctx.organization_id,
            owner_user_id=ctx.user_id,
            name=f"Stale check {backend}",
            instructions="",
            backend=backend,
            sandbox_connection_id=connection_id if backend == "service" else None,
            visibility="private",
        )
        db.add(project)
        await db.commit()
        return project.id


async def _run(ctx: AuthContext, project_id: UUID) -> RunProjectWorkspace:
    run = RunProjectWorkspace(
        _document_workspace(),
        ctx,
        audience=RunAudience(user_id=ctx.user_id),
        granted_scopes=SCOPES,
    )
    await run.select(project_id)
    return run


async def _timed(check: Callable[[], Awaitable[object]], count: int) -> list[float]:
    samples: list[float] = []
    for _ in range(count):
        started = time.perf_counter_ns()
        await check()
        samples.append((time.perf_counter_ns() - started) / 1e6)
    return samples


async def measure(
    case: Case,
    ctx: AuthContext,
    connection_id: UUID | None,
    *,
    series: int,
    checks: int,
    warmup: int,
) -> Result:
    """Arrange `case` in a new project, then time `series` x `checks` checks after `warmup`."""
    project_id = await _project(ctx, case.backend, connection_id)
    # Another run writes the files, so only the measured run's reads track them.
    writer = await _run(ctx, project_id)
    paths = [f"notes/file-{index:02d}.md" for index in range(case.files)]
    body = ("x" * 63 + "\n").encode() * (case.file_bytes // 64)
    # Opened as the project file tools open it, without their 256 KB text ceiling.
    async with writer._open() as workspace:
        for path in paths:
            await workspace.write_bytes(path, body)
        if case.untracked_bytes:
            await workspace.write_bytes("exports/archive.bin", b"\x00" * case.untracked_bytes)
        for index in range(case.untracked_files):
            await workspace.write_bytes(f"notes/{index:05}.md", b"n" * 1024)
    measured = await _run(ctx, project_id)
    for path in paths:
        await measured.read_file(path)
    if case.changed:
        async with writer._open() as workspace:
            await workspace.write_bytes(paths[0], body + b"changed\n")

    rss_before = _max_rss_mib()
    first = await measured.stale_shared_files()
    reported = first is not None and bool(first.changed)
    if reported != case.changed:
        raise RuntimeError(f"{case.name}: the check reported {first!r}")

    result = Result(case)
    await _timed(measured.stale_shared_files, warmup)

    async def one_series() -> tuple[list[float], dict[str, float]]:
        load_start = os.getloadavg()[0]
        samples = await _timed(measured.stale_shared_files, checks)
        load_end = os.getloadavg()[0]
        return samples, {**_summary(samples), "load_start": load_start, "load_end": load_end}

    runs = [await one_series() for _ in range(series)]
    for _ in range(MAX_REPEATS):
        busy = [i for i, (_, summary) in enumerate(runs) if _busy(summary)]
        p95s = [summary["p95"] for _, summary in runs]
        median = statistics.median(p95s)
        if not busy and max(p95s) <= min(p95s) * (1 + MAX_P95_SPREAD):
            break
        index = busy[0] if busy else max(range(len(runs)), key=lambda i: abs(p95s[i] - median))
        result.repeated.append(runs[index][1])
        runs[index] = await one_series()
    result.series = [summary for _, summary in runs]
    p95s = [summary["p95"] for summary in result.series]
    result.p95_spread = (min(p95s), max(p95s))
    result.pooled = _summary([sample for samples, _ in runs for sample in samples])

    tracemalloc.start()
    tracemalloc.reset_peak()
    await _timed(measured.stale_shared_files, 20)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    result.traced_peak_kib = round(peak / 1024, 1)
    result.max_rss_growth_mib = round(_max_rss_mib() - rss_before, 1)

    if case.backend == "state":
        # The paths as the run recorded them, which is what a check asks the database for.
        resolved = [path for (_, _, path) in measured._shared_reads]

        async def projection() -> None:
            async with get_db_context() as db:
                await workspace_repo.tracked_file_digests(
                    db, organization_id=ctx.organization_id, project_id=project_id, paths=resolved
                )

        result.repository_ms = _summary(await _timed(projection, checks))
        result.plans = await _explained(projection)
    return result


CASES = [
    *(
        Case(f"{backend}-{count}x4KiB", backend, count, 4096)
        for backend in ("service", "state")
        for count in (1, 5, 20)
    ),
    *(
        Case(f"{backend}-20x4KiB-changed", backend, 20, 4096, changed=True)
        for backend in ("service", "state")
    ),
    *(Case(f"{backend}-20x50KiB", backend, 20, 51_200) for backend in ("service", "state")),
    Case("state-1x4KiB-beside-50MiB", "state", 1, 4096, untracked_bytes=50 * 1024 * 1024),
    Case("state-1x4KiB-beside-2000x1KiB", "state", 1, 4096, untracked_files=2000),
]


def _write(out: Path, args: argparse.Namespace, results: list[Result]) -> None:
    report = {
        "machine": {"system": platform.platform(), "python": platform.python_version()},
        "settings": {"STALE_CHECKED_BYTES": STALE_CHECKED_BYTES, "debug": settings.DEBUG},
        "runs": {"series": args.series, "checks": args.checks, "warmup": args.warmup},
        "results": [asdict(result) for result in results],
    }
    out.write_text(json.dumps(report, indent=2))


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sandboxd-url", required=True)
    parser.add_argument("--series", type=int, default=5)
    parser.add_argument("--checks", type=int, default=200)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--only", nargs="*", help="Case names to run; all by default")
    parser.add_argument("--out", help="Write the results here as JSON")
    args = parser.parse_args()

    # A check runs in the API process, whose loop owns the pooled engines.
    claim_pooled_engines()
    try:
        await _measure_all(args)
    finally:
        release_pooled_engines()
        await engine.dispose()


async def _measure_all(args: argparse.Namespace) -> None:
    ctx, connection_id = await _owner(args.sandboxd_url)
    results: list[Result] = []
    for case in CASES:
        if args.only and case.name not in args.only:
            continue
        result = await measure(
            case,
            ctx,
            connection_id,
            series=args.series,
            checks=args.checks,
            warmup=args.warmup,
        )
        results.append(result)
        print(
            f"{case.name:32} p50 {result.pooled['p50']:8.2f}  p95 {result.pooled['p95']:8.2f}"
            f"  p95 spread {result.p95_spread[0]:.2f}-{result.p95_spread[1]:.2f} ms"
            f"  load {min(_loads(result)):.1f}-{max(_loads(result)):.1f}"
            f"  repeated {len(result.repeated)}"
            f"  traced peak {result.traced_peak_kib} KiB  max RSS +{result.max_rss_growth_mib} MiB"
            + (
                f"  repository p95 {result.repository_ms['p95']:.2f} ms"
                if result.repository_ms
                else ""
            )
            + "".join(
                f"\n    statement {index}: {plan['execution_ms']} ms,"
                f" {plan['shared_hit_blocks']} hit / {plan['shared_read_blocks']} read blocks"
                for index, plan in enumerate(result.plans or [], start=1)
            ),
            flush=True,
        )
        # Written after every case, so a run that fails later keeps what it measured.
        if args.out:
            _write(Path(args.out), args, results)


if __name__ == "__main__":
    asyncio.run(main())
