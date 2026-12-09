"""Agent runs the API queued, and the scheduled upkeep for run history.

For the one state a run can be left in that nothing in-process will ever
resolve: `running` with its process dead underneath it. Everything else a run
can end in is written by the run's own `finally`; these are the ceiling for the
runs that never got one - an hourly sweep for agent runs, and a minute sweep for
eval runs, which hold their organization's eval slots while they stand.
"""

import logging

from app.db.session import get_worker_db_context
from app.schemas.agent import AgentRunResult
from app.services import change_feed
from app.services.api_runs import ApiRunService
from app.services.run_reaper import RunReaperService
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.drafts import answer_in_thread
from app.services.web_chat_continuation import continue_in_web_chat, tell_chat_starter
from app.worker.jobs import ContinueWebChat, NotifyWebChatCompletion, RunAgent

logger = logging.getLogger(__name__)


async def reap_stale_runs() -> int:
    """Fail every run left `running` with no sign of life past `STALE_RUN_REAPED_AFTER_SECONDS`.

    Returns how many runs were reaped, so a caller can say what the sweep
    found without anybody reading the logs. Each is announced to open
    consoles once the session has committed it - a chat says "Working" over
    a reaped turn until it hears.
    """
    async with get_worker_db_context() as db:
        reaped = await RunReaperService(db).reap_stale()

    for event in reaped:
        await change_feed.publish(event)
    if reaped:
        # A warning rather than an info: each one is a process that died with
        # work in hand, and the spend it made is recorded nowhere.
        logger.warning("Stale-run sweep: %d run(s) reaped", len(reaped))
    return len(reaped)


async def reap_abandoned_evals() -> int:
    """Fail the eval runs whose worker went silent, and the attempts they left. Returns how many.

    Scheduled every minute (`app/worker/schedules.py`): a run whose worker died
    waits `EVAL_ABANDONED_AFTER_MINUTES` and at most one tick more.
    """
    async with get_worker_db_context() as db:
        evals = await RunReaperService(db).reap_abandoned_evals()
    if evals:
        logger.warning("Abandoned-eval sweep: %d eval run(s) and attempt(s) closed", evals)
    return evals


async def continue_web_chat(job: ContinueWebChat) -> None:
    """Continue a web chat run after its last parked call was decided (`app.services.web_chat_continuation`)."""
    await continue_in_web_chat(
        organization_id=job.organization_id,
        run_id=job.run_id,
        decider_user_id=job.decider_user_id,
        impersonator_id=job.impersonator_id,
        approval_id=job.approval_id,
    )


async def notify_web_chat_completion(job: NotifyWebChatCompletion) -> None:
    async with get_worker_db_context() as db:
        await tell_chat_starter(db, organization_id=job.organization_id, run_id=job.run_id)


async def run_agent(job: RunAgent) -> AgentRunResult:
    """An asynchronous API run: the synchronous call, made by the worker (`app.services.api_runs`).

    A run asked from a record comment also posts its answer in that thread.
    """
    async with get_worker_db_context() as db:
        runs = ApiRunService(db)
        result = await runs.run(job)
        if job.reply is not None:
            await answer_in_thread(
                VirtualTableService(db), await runs.asker(job), job.agent_id, job.reply, result
            )
        return result
