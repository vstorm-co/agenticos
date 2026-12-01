"""The daily copy of each resource's last use, out of the tables retention deletes."""

import logging

from app.db.session import get_worker_db_context
from app.services.usage import UsageService

logger = logging.getLogger(__name__)


async def aggregate_resource_last_uses() -> int:
    """Copy every use since the last successful pass into `resource_last_uses`.

    One transaction: the watermark moves only with the rows it vouches for, so a
    pass that fails half-way is read again in full by the next one.

    Returns:
        How many rows were inserted or moved forward.
    """
    async with get_worker_db_context() as db:
        result = await UsageService(db).aggregate()
    written = sum(result.written.values())
    logger.info(
        "resource_last_uses_aggregated",
        extra={"written": written, "pruned": result.pruned, "through": result.through.isoformat()},
    )
    return written
