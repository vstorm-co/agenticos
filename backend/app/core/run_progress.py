"""What a running run is doing right now, for whoever watches its agent from elsewhere.

The chat sidebar shows a person's agents with their current step - "Searching
knowledge · 2 min" - while the run that does it may be executing in another
process: a worker's child for a routine, another API instance for a chat. The
step is therefore stored on the run's row, and the only writer that row has
while the model works is the run's heartbeat (`app.services.run_heartbeat`).

So this is the hand-off between the two, inside the executing process: a tool
call marks its step here (`RecordRunStep`), and the heartbeat that registered the
run wakes on the change and writes it. Keyed by run id in a process-local map
rather than carried on the agent's dependencies, because the heartbeat starts
before those dependencies are built and a resumed run builds new ones.
"""

import asyncio
import contextlib
from collections.abc import Generator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

STEP_MAX_LENGTH = 128
"""The stored column's width; a longer tool name is cut, never refused."""


@dataclass
class RunProgress:
    """The tools one run is executing, in the order they started.

    A model may call several tools at once, so this is a list: the step shown is
    the latest one still running, and the model's own turn (no tool running) is
    `None`.
    """

    _running: list[tuple[int, str, datetime]] = field(default_factory=list)
    _next: int = 0
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def step(self) -> str | None:
        return self._running[-1][1] if self._running else None

    @property
    def since(self) -> datetime | None:
        return self._running[-1][2] if self._running else None

    @contextlib.contextmanager
    def running(self, tool: str) -> Generator[None]:
        """Show `tool` as the run's step until the block ends, however it ends."""
        token = self._next
        self._next += 1
        self._running.append((token, tool[:STEP_MAX_LENGTH], datetime.now(UTC)))
        self.changed.set()
        try:
            yield
        finally:
            self._running = [entry for entry in self._running if entry[0] != token]
            self.changed.set()


_tracked: dict[UUID, RunProgress] = {}


@contextlib.contextmanager
def tracking(run_id: UUID) -> Generator[RunProgress]:
    """Register `run_id` in this process for as long as its heartbeat beats."""
    progress = RunProgress()
    _tracked[run_id] = progress
    try:
        yield progress
    finally:
        if _tracked.get(run_id) is progress:
            del _tracked[run_id]


def progress_of(run_id: UUID | None) -> RunProgress | None:
    """The progress of a run this process is executing, or `None` for any other."""
    return None if run_id is None else _tracked.get(run_id)
