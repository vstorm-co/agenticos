"""The indexing heartbeat refreshes the last milestone and never fails the work."""

import asyncio

import pytest

from app.services.rag import ingestion
from app.services.rag.ingestion import _RememberingProgress, _with_heartbeat


@pytest.mark.anyio
async def test_the_milestone_is_refreshed_while_the_step_runs(monkeypatch) -> None:
    monkeypatch.setattr(ingestion, "_HEARTBEAT_SECONDS", 0.01)
    calls: list[tuple[str, int | None, int | None]] = []
    refreshed = asyncio.Event()

    async def report(stage, completed=None, total=None) -> None:
        calls.append((stage, completed, total))
        if len(calls) >= 3:
            refreshed.set()

    progress = _RememberingProgress(report)
    await progress("reading_pages", 3, 10)

    async def work() -> str:
        await asyncio.wait_for(refreshed.wait(), timeout=5)
        return "parsed"

    assert await _with_heartbeat(progress, work()) == "parsed"
    assert len(calls) >= 3
    assert set(calls) == {("reading_pages", 3, 10)}


@pytest.mark.anyio
async def test_a_failed_refresh_does_not_fail_the_finished_work(monkeypatch) -> None:
    monkeypatch.setattr(ingestion, "_HEARTBEAT_SECONDS", 0.01)
    beats = 0
    refreshed_after_failure = asyncio.Event()

    async def report(stage, completed=None, total=None) -> None:
        nonlocal beats
        beats += 1
        if beats >= 3:
            refreshed_after_failure.set()
        if beats > 1:
            raise ConnectionRefusedError("Postgres is restarting")

    progress = _RememberingProgress(report)
    await progress("indexing")

    async def work() -> str:
        await asyncio.wait_for(refreshed_after_failure.wait(), timeout=5)
        return "stored"

    assert await _with_heartbeat(progress, work()) == "stored"
    # The failed refresh did not stop the next one.
    assert beats >= 3


@pytest.mark.anyio
async def test_without_a_reporter_the_work_just_runs() -> None:
    async def work() -> int:
        return 7

    assert await _with_heartbeat(None, work()) == 7


@pytest.mark.anyio
async def test_a_failing_step_still_raises(monkeypatch) -> None:
    monkeypatch.setattr(ingestion, "_HEARTBEAT_SECONDS", 0.01)

    async def report(stage, completed=None, total=None) -> None:
        return None

    async def work() -> None:
        raise ValueError("parse failed")

    with pytest.raises(ValueError, match="parse failed"):
        await _with_heartbeat(_RememberingProgress(report), work())
