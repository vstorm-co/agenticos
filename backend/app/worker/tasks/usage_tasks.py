"""The daily copy of each resource's last use, out of the tables retention deletes."""

import logging

from app.db.session import get_worker_db_context
from app.services.background_jobs import enqueue
from app.services.usage import UsageService
from app.worker.jobs import PLAN_HOUSEKEEPING, Tick

logger = logging.getLogger(__name__)


async def aggregate_resource_last_uses() -> int:
    """Copy every use since the last successful pass into `resource_last_uses`.

    One transaction: the watermark moves only with the rows it vouches for, so a
    pass that fails half-way is read again in full by the next one.
    The housekeeping pass is queued in the same transaction, so it runs only
    after a pass that committed, over the usage that pass vouches for.

    Returns:
        How many rows were inserted or moved forward.
    """
    async with get_worker_db_context() as db:
        result = await UsageService(db).aggregate()
        await enqueue(db, PLAN_HOUSEKEEPING, Tick(scheduled_for=result.through))
    written = sum(result.written.values())
    logger.info(
        "resource_last_uses_aggregated",
        extra={"written": written, "pruned": result.pruned, "through": result.through.isoformat()},
    )
    return written
