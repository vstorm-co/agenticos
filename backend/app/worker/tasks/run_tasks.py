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
from app.services.app_agent_actions import settle_task
from app.services.run_reaper import RunReaperService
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

    A run asked from a record comment posts nothing: its answer waits for the
    person who asked (`DraftOperations.post_answer`).
    """
    async with get_worker_db_context() as db:
        return await ApiRunService(db).run(job)


async def settle_lost_run(job: RunAgent, _reason: str) -> None:
    """An App's agent run the queue gave up on: its task says it failed.

    A request refused before its run existed - its agent archived since it was
    queued - otherwise left the task `queued` with nobody polling it (Codex, #3991).
    A run that did start is followed by the task itself; only its latest submission's
    run may set the status.
    """
    if job.app_task_id is None:
        return
    async with get_worker_db_context() as db:
        await settle_task(db, job.organization_id, job.app_task_id, "failed", job.app_submission_id)
