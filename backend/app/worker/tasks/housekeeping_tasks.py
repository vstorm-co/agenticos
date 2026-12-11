"""The nightly housekeeping pass and the weekly digest: one job per organization each.

The pass is chained to the daily last-use aggregation rather than scheduled on its
own clock, so it never reads usage older than the aggregation just finished, and a
failed aggregation queues nothing. The digest is planned every hour, for the
organizations with a member whose Monday morning has come.
"""

import logging
from datetime import UTC, datetime

from app.db.session import get_worker_db_context
from app.repositories import organization_repo
from app.services.background_jobs import enqueue
from app.services.housekeeping import (
    ApiKeyRevocationPolicy,
    Digest,
    HousekeepingService,
    organizations_due,
)
from app.worker.jobs import (
    COMPUTE_HOUSEKEEPING,
    SEND_HOUSEKEEPING_DIGEST,
    ComputeHousekeeping,
    SendHousekeepingDigest,
    Tick,
)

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
    delay cannot raise a finding the stated usage snapshot does not support. A key's
    warning is dated when the job runs, so the same delay cannot shorten its week.

    Returns:
        How many findings were opened.
    """
    async with get_worker_db_context() as db:
        revocation = await ApiKeyRevocationPolicy(db).apply(
            payload.organization_id, as_of=payload.as_of, now=datetime.now(UTC)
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


def digest_dedupe_key(payload: SendHousekeepingDigest) -> str:
    return f"housekeeping-digest:{payload.organization_id}:{payload.scheduled_for:%Y-%m-%dT%H}"


async def plan_housekeeping_digests(tick: Tick) -> int:
    """Queue one `send-housekeeping-digest` per organization with a member due one at `tick`.

    Returns:
        How many were queued; an organization already queued for that hour is skipped.
    """
    queued = 0
    async with get_worker_db_context() as db:
        for organization_id in await organizations_due(db, now=tick.scheduled_for):
            payload = SendHousekeepingDigest(
                organization_id=organization_id, scheduled_for=tick.scheduled_for
            )
            job_id = await enqueue(
                db,
                SEND_HOUSEKEEPING_DIGEST,
                payload,
                organization_id=organization_id,
                dedupe_key=digest_dedupe_key(payload),
            )
            if job_id is not None:
                queued += 1
    logger.info("housekeeping_digests_planned", extra={"queued": queued})
    return queued


async def send_housekeeping_digest(payload: SendHousekeepingDigest) -> int:
    """Write one organization's digests as of `scheduled_for`, never the clock.

    A retry computes the same week, so a member already written to is skipped.

    Returns:
        How many members it was written to.
    """
    async with get_worker_db_context() as db:
        return await Digest(db, payload.organization_id, now=payload.scheduled_for).send()
