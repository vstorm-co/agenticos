"""The nightly housekeeping pass: one job per organization, after usage is aggregated.

It is chained to the daily last-use aggregation rather than scheduled on its own
clock, so it never reads usage older than the aggregation just finished, and a
failed aggregation queues nothing.
"""

import logging

from app.db.session import get_worker_db_context
from app.repositories import organization_repo
from app.services.background_jobs import enqueue
from app.services.housekeeping import ApiKeyRevocationPolicy, HousekeepingService
from app.worker.jobs import COMPUTE_HOUSEKEEPING, ComputeHousekeeping, Tick

logger = logging.getLogger(__name__)


def compute_dedupe_key(payload: ComputeHousekeeping) -> str:
    return f"housekeeping:{payload.organization_id}:{payload.as_of.date().isoformat()}"


async def plan_housekeeping(tick: Tick) -> int:
    """Queue one `compute-housekeeping` per organization for the aggregation at `tick`.

    Returns:
        How many were queued; an organization already queued for that day is skipped.
    """
    queued = 0
    async with get_worker_db_context() as db:
        for organization_id in await organization_repo.list_ids(db):
            payload = ComputeHousekeeping(organization_id=organization_id, as_of=tick.scheduled_for)
            job_id = await enqueue(
                db,
                COMPUTE_HOUSEKEEPING,
                payload,
                organization_id=organization_id,
                dedupe_key=compute_dedupe_key(payload),
            )
            if job_id is not None:
                queued += 1
    logger.info("housekeeping_planned", extra={"queued": queued})
    return queued


async def compute_housekeeping(payload: ComputeHousekeeping) -> int:
    """Apply one organization's unused API key policy, then bring its findings in line with its
    rules, as of the aggregation it follows.

    The policy goes first, so a key it warns about has a finding its owner can act
    on from the same pass, and a key it revokes has none.

    Thresholds are measured at `as_of` rather than when the job runs, so a queue
    delay cannot raise a finding the stated usage snapshot does not support.

    Returns:
        How many findings were opened.
    """
    async with get_worker_db_context() as db:
        revocation = await ApiKeyRevocationPolicy(db).apply(
            payload.organization_id, now=payload.as_of
        )
        result = await HousekeepingService(db).compute(payload.organization_id, now=payload.as_of)
    logger.info(
        "housekeeping_computed",
        extra={
            "organization_id": str(payload.organization_id),
            "opened": result.opened,
            "refreshed": result.refreshed,
            "closed": result.closed,
            "keys_warned": revocation.warned,
            "keys_revoked": revocation.revoked,
        },
    )
    return result.opened
