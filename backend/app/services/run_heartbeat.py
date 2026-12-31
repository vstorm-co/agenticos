"""A running run's sign of life, so a dead process's runs end in minutes.

A run's row is committed `running` before its model is called, and only the
process executing it ever finishes it. When that process dies - a deploy, an
OOM, a restart mid-turn - nothing says so, and the stale-run sweep used to wait
six hours before ending the row, while the chat said "Working" over a turn
nothing was answering. While its model works the executing process stamps the
row every few seconds, so the sweep can end a run that went quiet after a
couple of minutes (`RunReaperService`).

Each run beats for itself, from inside the process executing it, rather than
one loop per process over a registry: a worker executes jobs in child
processes, which a registry in the parent never sees.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from uuid import UUID

import anyio

from app.core import run_progress
from app.core.config import settings
from app.core.run_progress import RunProgress
from app.db.session import get_db_context
from app.repositories import agent_run_repo

logger = logging.getLogger(__name__)

_STEP_WRITE_GAP_SECONDS = 1.0
"""The shortest time between two stamps, however quickly the run changes tool."""

_LAST_WRITE_SECONDS = 2.0
"""The longest the end of a run waits for a stamp that is being written."""


async def _beat(run_id: UUID, every: float, progress: RunProgress, writing: asyncio.Lock) -> None:
    # A change of step wakes the beat early, so the step a watcher sees is the
    # one running now rather than one up to a beat old; the pause after every
    # write keeps a burst of quick tool calls to one write per pause.
    pause = min(_STEP_WRITE_GAP_SECONDS, every)
    while True:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(progress.changed.wait(), timeout=every)
        progress.changed.clear()
        # A beat that fails is logged and the next one tried: the run itself is
        # fine, and ending it over a dropped connection would be the sweep's
        # mistake made early. Missing beats long enough is what the sweep is for.
        try:
            async with writing, get_db_context() as db:
                await agent_run_repo.beat_run(
                    db,
                    run_id=run_id,
                    at=datetime.now(UTC),
                    step=progress.step,
                    step_at=progress.since,
                )
        except Exception:
            logger.exception("run_heartbeat_failed", extra={"run_id": str(run_id)})
        await asyncio.sleep(pause)


@contextlib.asynccontextmanager
async def run_heartbeat(run_id: UUID) -> AsyncGenerator[None]:
    """Stamp `run_id` as alive every `RUN_HEARTBEAT_SECONDS` until the block ends.

    Each stamp also writes the tool the run is executing (`app.core.run_progress`),
    and a change of tool stamps at once rather than at the next beat.

    Its own session per beat, never the run's: the run holds no connection
    while its model works (#12), and a beat must not open a transaction on the
    session the run's terminal write commits.
    """
    writing = asyncio.Lock()
    with run_progress.tracking(run_id) as progress:
        beating = asyncio.create_task(
            _beat(run_id, settings.RUN_HEARTBEAT_SECONDS, progress, writing),
            name=f"run-heartbeat:{run_id}",
        )
        try:
            yield
        finally:
            try:
                # asyncpg, cancelled while it connects, can leave a future with an
                # error that nobody awaits, so a write that has begun may finish.
                with anyio.move_on_after(_LAST_WRITE_SECONDS, shield=True):
                    await writing.acquire()
            finally:
                beating.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await beating
