"""Stopping the agent run a workflow step is executing, from outside its worker.

The request and the execution are in different processes, so the signal is the
database (`workflow_run_repo.agent_stop_requested`): the step's attempt carries a
stop, or its run - or a run that called it - was cancelled or spent its budget.
The worker that owns the run asks every few seconds, the way a background topic
watches for its own stop (`conversation_tasks`).

What is cancelled is only the agent's own loop, in a task of its own. The runner
around it is not, so the run's status and spend are written as for any other
ending, and neither is the worker's loop, so every other run on it goes on.
Cancelling the task also cancels an MCP request in flight: the client tells the
server (`notifications/cancelled`) before it lets go.

The wait for that is bounded. A task that has not ended by then is left behind,
gated (`app.core.run_stop`) so it can start nothing more, and the outcome is
reported unknown rather than guessed.
"""

import asyncio
import contextlib
import logging
from collections.abc import Callable, Coroutine
from typing import Any
from uuid import UUID

from app.agents.model_context import checking_model_context
from app.core.run_stop import RunAbandoned, RunStopped, StopGate, current_gate, gated
from app.db.session import get_db_context
from app.repositories import workflow_run as workflow_run_repo
from app.services.workflow_execution import context

logger = logging.getLogger(__name__)

STOP_POLL_SECONDS = 2.0
STOP_GRACE_SECONDS = 30.0
"""How long a cancelled agent may take to let go before its worker moves on."""

_abandoned: set[asyncio.Task[Any]] = set()
"""Held so a task that outlived its stop is not collected mid-way."""


async def _requested(dispatch: context.DispatchContext) -> bool:
    """Whether this step's agent was asked to stop. A failed read is asked again."""
    try:
        async with get_db_context() as db:
            return await workflow_run_repo.agent_stop_requested(
                db, node_run_id=dispatch.node_run_id, attempt_no=dispatch.attempt_no
            )
    except Exception:
        logger.exception(
            "workflow_agent_stop_check_failed", extra={"node_run_id": str(dispatch.node_run_id)}
        )
        return False


async def _watch(dispatch: context.DispatchContext) -> None:
    while True:
        await asyncio.sleep(STOP_POLL_SECONDS)
        if await _requested(dispatch):
            return


def _let_go(task: asyncio.Task[Any], run_id: UUID) -> None:
    """Leave a task that ignored its cancellation, and log how it ends."""
    logger.warning("workflow_agent_stop_abandoned", extra={"run_id": str(run_id)})
    _abandoned.add(task)

    def ended(done: asyncio.Task[Any]) -> None:
        _abandoned.discard(done)
        error = None if done.cancelled() else done.exception()
        logger.info(
            "workflow_agent_stop_abandoned_ended",
            extra={"run_id": str(run_id), "error": type(error).__name__ if error else None},
        )

    task.add_done_callback(ended)


async def _wind_down(task: asyncio.Task[Any], gate: StopGate, run_id: UUID) -> bool:
    """Close the gate, cancel the task and wait for it; `False` if it did not end in time."""
    gate.stopped = True
    task.cancel()
    try:
        await asyncio.wait({task}, timeout=STOP_GRACE_SECONDS)
    finally:
        if not task.done():
            _let_go(task, run_id)
    return task.done()


async def run_stoppable[T](run_id: UUID, work: Callable[[], Coroutine[Any, Any, T]]) -> T:
    """Do an agent run's `work`, stopping it when its workflow says so.

    Outside a workflow step this is `work()` and nothing else, and so is a run
    nested in one already watched: the outer stop reaches it.

    A result that arrives while the agent is winding down is returned: the work was
    finished, and settling the step decides what may still come of it.

    Raises:
        RunStopped: The run was stopped before it answered.
        RunAbandoned: The caller was cancelled and the agent did not end in time.
    """
    dispatch = context.active()
    if dispatch is None or current_gate() is not None:
        return await work()
    if await _requested(dispatch):
        context.report_agent_stop(outcome_unknown=False)
        raise RunStopped
    gate = StopGate()
    with gated(gate), checking_model_context(gate.check):
        working = asyncio.create_task(work(), name=f"workflow-agent:{run_id}")
    watching = asyncio.create_task(_watch(dispatch), name=f"workflow-agent-stop:{run_id}")
    try:
        await asyncio.wait({working, watching}, return_when=asyncio.FIRST_COMPLETED)
        if working.done():
            return working.result()
        logger.info("workflow_agent_stopping", extra={"run_id": str(run_id)})
        ended = await _wind_down(working, gate, run_id)
    except asyncio.CancelledError as cancelled:
        # The step's own time limit or the worker shutting down, not a stop: the
        # agent ends with its caller, and the caller sees the cancellation.
        if not gate.stopped and not working.done():
            # Cancelled again while waiting: it is raised below either way.
            with contextlib.suppress(asyncio.CancelledError):
                await _wind_down(working, gate, run_id)
        if not working.done():
            raise RunAbandoned from cancelled
        raise
    finally:
        watching.cancel()
    if ended and not working.cancelled():
        error = working.exception()
        if error is None:
            return working.result()
        if not isinstance(error, RunStopped):
            logger.warning(
                "workflow_agent_stop_error",
                extra={"run_id": str(run_id)},
                exc_info=error,
            )
    outcome_unknown = gate.outcome_unknown or not ended
    context.report_agent_stop(outcome_unknown=outcome_unknown)
    raise RunStopped(outcome_unknown=outcome_unknown, abandoned=not ended)
