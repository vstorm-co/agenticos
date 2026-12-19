"""App tasks' background work: delivering an ended run's files, and cleaning up idle copies (#3712)."""

from datetime import UTC, datetime

from app.core.background import spawn_after_commit
from app.db.session import get_worker_db_context
from app.services.app_task import AppTaskService
from app.services.file_storage import delete_files_best_effort
from app.worker.jobs import CollectAppTaskRun


async def collect_run(payload: CollectAppTaskRun) -> int:
    """Deliver the files of a run that ended to its task, as the run's own principal."""
    async with get_worker_db_context() as db:
        delivered = await AppTaskService(db).collect(
            payload.organization_id, payload.run_id, pause_after_reservation=True
        )
    if delivered is not None:
        return delivered
    # Keep the selected folder across worker crashes, including for external workspaces.
    async with get_worker_db_context() as db:
        delivered = await AppTaskService(db).collect(payload.organization_id, payload.run_id)
        assert delivered is not None
        return delivered


async def settle_lost_collect(payload: CollectAppTaskRun, _reason: str) -> None:
    """A delivery the queue gave up on: the task says so, and its page stops waiting.

    The job's own error stays in the queue's record; the task's history is read by the
    people the task belongs to.
    """
    async with get_worker_db_context() as db:
        await AppTaskService(db).settle_lost_delivery(payload.organization_id, payload.run_id)


async def expire_scratch() -> int:
    """Remove the input copies of tasks idle past `APP_TASK_SCRATCH_DAYS`, after commit."""
    async with get_worker_db_context() as db:
        paths = await AppTaskService(db).expire_scratch(now=datetime.now(UTC))
        spawn_after_commit(db, delete_files_best_effort(paths), name="app-task-scratch")
    return len(paths)
