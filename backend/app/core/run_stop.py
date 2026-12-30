"""The gate a stopped agent run closes, so nothing it still has going acts again.

Cancelling the task a run executes in is a request, not a guarantee: a tool may
swallow the cancellation, and a call already at a remote system cannot be taken
back. So a stop does two things here, inside the executing process. It closes the
gate, after which no model request and no tool call of the run starts, whatever
code survived the cancellation. And it remembers whether a call that may have
changed something was cut off, which is the difference between "stopped" and
"stopped, and we do not know what that call did".

Carried in a context variable rather than keyed by run id: every task a run
starts - a delegate, a background tool, one that outlives its cancellation -
copies its creator's context, and an unrelated run in the same process never
sees it.
"""

import asyncio
import contextlib
from collections.abc import Generator
from contextvars import ContextVar
from dataclasses import dataclass

STOPPED = "Stopped from its workflow; no action was left unfinished"
STOPPED_OUTCOME_UNKNOWN = (
    "Stopped from its workflow while an action was under way; it may still have taken effect"
)


class RunStopped(Exception):
    """This run was asked to stop.

    Attributes:
        outcome_unknown: A call that may have acted was cut off before it answered.
        abandoned: The run's own task did not end within the time allowed for it.
    """

    def __init__(self, *, outcome_unknown: bool = False, abandoned: bool = False) -> None:
        super().__init__(STOPPED_OUTCOME_UNKNOWN if outcome_unknown else STOPPED)
        self.outcome_unknown = outcome_unknown
        self.abandoned = abandoned


class RunAbandoned(asyncio.CancelledError):
    """The run's caller was cancelled, and the run's own task did not end in time.

    A cancellation to everyone it passes, so a time limit or a shutdown acts as for
    any other. It has a type of its own because the task left behind may still spend.
    """


@dataclass(slots=True)
class StopGate:
    """Whether one run may still start anything, and what its stop cut off."""

    stopped: bool = False
    _interrupted: bool = False
    _outstanding: int = 0

    @property
    def outcome_unknown(self) -> bool:
        """Whether a call that may have acted was cut off, or has still not answered."""
        return self._interrupted or self._outstanding > 0

    def refuse(self) -> None:
        """Raise `RunStopped` once the run was stopped."""
        if self.stopped:
            raise RunStopped(outcome_unknown=self.outcome_unknown)

    async def check(self) -> None:
        """`refuse`, in the shape `checking_model_context` asks before a request."""
        self.refuse()

    @contextlib.contextmanager
    def acting(self) -> Generator[None]:
        """Hold a call that may change something outside the run.

        One that answers is known, even during a stop. One that ends any other way
        after the stop is not: it was cut off, and may have acted first.
        """
        self.refuse()
        self._outstanding += 1
        try:
            yield
        except BaseException:
            self._interrupted = self._interrupted or self.stopped
            raise
        finally:
            self._outstanding -= 1


_gate: ContextVar[StopGate | None] = ContextVar("run_stop_gate", default=None)


def current_gate() -> StopGate | None:
    """The gate of the run executing here, or `None` for one nothing can stop."""
    return _gate.get()


@contextlib.contextmanager
def gated(gate: StopGate) -> Generator[None]:
    """Put the block, and every task it starts, behind `gate`."""
    token = _gate.set(gate)
    try:
        yield
    finally:
        _gate.reset(token)
