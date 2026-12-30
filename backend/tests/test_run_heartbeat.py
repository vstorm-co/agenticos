"""A running run's sign of life (#2301).

The process executing a run stamps it every few seconds, so the stale-run sweep
can tell a dead process from a slow model in minutes. What the stamp writes is
proved against Postgres in `tests/integration/test_stale_run_reaping.py`; these
cover the beat itself - its rhythm, a failed write, and that it stops.
"""

import asyncio
import contextlib
import uuid
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock

import anyio
import pytest

from app.core import run_progress
from app.repositories import agent_run_repo
from app.services import run_heartbeat as heartbeat_module
from app.services.run_heartbeat import run_heartbeat

pytestmark = pytest.mark.anyio

RUN = uuid.uuid4()


@pytest.fixture
def beats(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Every stamp, through a session of its own, every few milliseconds."""

    @contextlib.asynccontextmanager
    async def session() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    stamp = AsyncMock()
    monkeypatch.setattr(heartbeat_module, "get_db_context", session)
    monkeypatch.setattr(agent_run_repo, "beat_run", stamp)
    monkeypatch.setattr(heartbeat_module.settings, "RUN_HEARTBEAT_SECONDS", 0.01)
    return stamp


def observe_beats(beats: AsyncMock, count: int, *, fail_first: bool = False) -> asyncio.Event:
    """Signal observed writes; runner load must not decide how many fit in 50 ms."""
    observed = asyncio.Event()

    async def stamp(*_args: object, **_kwargs: object) -> None:
        if fail_first and beats.await_count == 1:
            raise ConnectionError("gone")
        if beats.await_count >= count:
            observed.set()

    beats.side_effect = stamp
    return observed


class SlowWrite:
    """A session that opens only once the test lets it, and says how that ended."""

    def __init__(self) -> None:
        self.begun = asyncio.Event()
        self.may_finish = asyncio.Event()
        self.ended: str | None = None

    @contextlib.asynccontextmanager
    async def session(self) -> AsyncGenerator[MagicMock]:
        self.begun.set()
        try:
            await self.may_finish.wait()
        except asyncio.CancelledError:
            self.ended = "cancelled"
            raise
        yield MagicMock()
        self.ended = "written"


async def test_a_running_run_is_stamped_every_beat(beats: AsyncMock) -> None:
    observed = observe_beats(beats, 2)
    async with run_heartbeat(RUN):
        await asyncio.wait_for(observed.wait(), timeout=2)

    assert beats.await_count >= 2
    assert {call.kwargs["run_id"] for call in beats.await_args_list} == {RUN}


async def test_a_failed_stamp_is_logged_and_the_next_one_tried(
    beats: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    """The run is fine; ending it over a dropped connection would be the sweep's
    mistake made early."""
    observed = observe_beats(beats, 2, fail_first=True)

    async with run_heartbeat(RUN):
        await asyncio.wait_for(observed.wait(), timeout=2)

    assert beats.await_count >= 2
    assert "run_heartbeat_failed" in caplog.text


async def test_the_beat_stops_with_the_run(beats: AsyncMock) -> None:
    observed = observe_beats(beats, 1)
    async with run_heartbeat(RUN):
        await asyncio.wait_for(observed.wait(), timeout=2)
    stamped = beats.await_count

    await asyncio.sleep(0.05)

    assert beats.await_count == stamped


async def test_the_beat_stops_when_the_run_raises(beats: AsyncMock) -> None:
    """A run that fails or is cancelled still takes its heartbeat with it."""
    with pytest.raises(RuntimeError):
        async with run_heartbeat(RUN):
            raise RuntimeError("model down")
    stamped = beats.await_count

    await asyncio.sleep(0.05)

    assert beats.await_count == stamped


async def test_each_stamp_carries_the_running_tool(beats: AsyncMock) -> None:
    """A watcher elsewhere reads the step off the row the beat writes."""
    observed = observe_beats(beats, 1)
    async with run_heartbeat(RUN):
        progress = run_progress.progress_of(RUN)
        assert progress is not None
        with progress.running("search_knowledge"):
            await asyncio.wait_for(observed.wait(), timeout=2)

    stamped = beats.await_args_list[0].kwargs
    assert stamped["step"] == "search_knowledge"
    assert stamped["step_at"] is not None


async def test_a_change_of_tool_is_written_before_the_next_beat(
    beats: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heartbeat_module.settings, "RUN_HEARTBEAT_SECONDS", 60.0)
    observed = observe_beats(beats, 1)
    async with run_heartbeat(RUN):
        progress = run_progress.progress_of(RUN)
        assert progress is not None
        with progress.running("web_fetch"):
            await asyncio.wait_for(observed.wait(), timeout=2)

    assert beats.await_args_list[0].kwargs["step"] == "web_fetch"


async def test_the_run_is_forgotten_when_the_beat_ends(beats: AsyncMock) -> None:
    async with run_heartbeat(RUN):
        assert run_progress.progress_of(RUN) is not None
    assert run_progress.progress_of(RUN) is None


@pytest.fixture
def slow_write(beats: AsyncMock, monkeypatch: pytest.MonkeyPatch) -> SlowWrite:
    """A stamp that is still opening its session when the run ends."""
    write = SlowWrite()
    monkeypatch.setattr(heartbeat_module, "get_db_context", write.session)
    return write


async def test_a_run_that_ends_lets_the_write_that_has_begun_finish(slow_write: SlowWrite) -> None:
    async with run_heartbeat(RUN):
        await asyncio.wait_for(slow_write.begun.wait(), timeout=2)
        asyncio.get_running_loop().call_soon(slow_write.may_finish.set)

    assert slow_write.ended == "written"


async def test_a_write_that_hangs_holds_the_end_of_a_run_only_briefly(
    slow_write: SlowWrite, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heartbeat_module, "_LAST_WRITE_SECONDS", 0.01)

    async with asyncio.timeout(2):
        async with run_heartbeat(RUN):
            await slow_write.begun.wait()

    assert slow_write.ended == "cancelled"


async def _run_in_a_cancelled_scope(write: SlowWrite) -> None:
    with anyio.CancelScope() as scope:
        async with run_heartbeat(RUN):
            await write.begun.wait()
            scope.cancel()
            await anyio.sleep_forever()


async def test_a_cancelled_scope_lets_the_write_that_has_begun_finish(
    slow_write: SlowWrite,
) -> None:
    asyncio.get_running_loop().call_later(0.1, slow_write.may_finish.set)

    async with asyncio.timeout(2):
        await _run_in_a_cancelled_scope(slow_write)

    assert slow_write.ended == "written"


async def test_a_cancelled_scope_still_cuts_off_a_write_that_hangs(
    slow_write: SlowWrite, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heartbeat_module, "_LAST_WRITE_SECONDS", 0.01)

    async with asyncio.timeout(2):
        await _run_in_a_cancelled_scope(slow_write)

    assert slow_write.ended == "cancelled"


async def test_a_run_cancelled_while_its_last_write_finishes_stops_at_once(
    slow_write: SlowWrite, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heartbeat_module, "_LAST_WRITE_SECONDS", 60)
    ending = asyncio.Event()

    async def run() -> None:
        async with run_heartbeat(RUN):
            await slow_write.begun.wait()
            ending.set()

    task = asyncio.create_task(run())
    await asyncio.wait_for(ending.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=2)

    assert slow_write.ended == "cancelled"
