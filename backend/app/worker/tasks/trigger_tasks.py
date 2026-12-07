"""Agent triggers - the heartbeat that fires scheduled runs, and the run itself.

Two halves (see `docs/design/heartbeat-triggers-plan.md`, sections 3 and 4):

* `check_agent_triggers` is the heartbeat, the `check-agent-triggers` schedule
  (`app/worker/schedules.py`), every minute. Each tick claims the triggers due
  now - `FOR UPDATE SKIP LOCKED`, so a tick that outruns its own minute cannot
  be double-claimed by the next - and queues one `fire-trigger` job per claimed
  trigger in the claim's own transaction, so a slow agent run never holds the
  tick open and no claim is ever left without its fire.
* `fire_trigger` is one fired run, as its own job on the agent pool so it is
  capped by the pool's concurrency and isolated from the tick that scheduled it.
  The work is `AgentTriggerService.fire`, which runs the agent as the trigger's
  creator through the ordinary run path.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from app.db.session import get_worker_db_context
from app.schemas.agent_trigger import TriggerFireResult
from app.services import trigger_dedupe
from app.worker.jobs import DeliverRoutineAnswer, FireTrigger

if TYPE_CHECKING:  # pragma: no cover - imported for typing only
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db.models.mcp_connection import McpConnection

logger = logging.getLogger(__name__)


async def check_agent_triggers() -> None:
    """Heartbeat: claim the triggers due now and queue a fire for each.

    The claim, the advance of each trigger's `next_fire_at` and the queued fires
    commit together: a submit that raised after the claim used to leave it
    unclear whether the run had started (#589), and that question no longer has
    a moment to arise in.
    """
    from app.services.agent_trigger import AgentTriggerService

    async with get_worker_db_context() as db:
        service = AgentTriggerService(db)
        now = datetime.now(UTC)
        await service.expire_due(now=now)
        await service.resume_device_waits()
        triggers = await service.claim_and_advance(now=now)
    logger.info("agent_triggers_check", extra={"queued": len(triggers)})


async def _poll_one_grant(db: AsyncSession, grant: McpConnection, source: str) -> int:
    """Read one connected account, queue a fire for what arrived, and record where it got to.

    Extracted so the tick can isolate a grant: see the caller. Answers how many
    fires were queued.
    """
    from app.services.agent_trigger import AgentTriggerService
    from app.services.mcp_connection import McpConnectionService, RevokedGrant
    from app.services.workflow_exposure import WorkflowExposureService

    assert grant.organization_id is not None, "a portal grant is always created org-scoped"
    triggers = AgentTriggerService(db)
    source_admissions = await triggers.polled_source_admissions(
        organization_id=grant.organization_id, event_source=source, connection=grant
    )
    places = await triggers.polled_places(
        organization_id=grant.organization_id,
        event_source=source,
        source_admissions=source_admissions,
    )
    workflows = WorkflowExposureService(db)
    watched_by_workflows: dict[str, datetime] = {}
    if source == "outlook":
        # Graph is read a folder at a time, so the folders workflows watch are read
        # too; a place both watch is read from the earlier of their moments.
        watched_by_workflows = await workflows.polled_places(organization_id=grant.organization_id)
        for place, since in watched_by_workflows.items():
            places[place] = min(places.get(place, since), since)
    if not source_admissions and not (
        source in {"gmail", "outlook"}
        and await workflows.has_polled_email(organization_id=grant.organization_id, source=source)
    ):
        return 0
    # Only a workflow reads a message's HTML, so only its places pay for the request.
    read = await McpConnectionService(db).poll_grant(
        grant, places=places, html_places=watched_by_workflows.keys()
    )
    if isinstance(read, RevokedGrant):
        # Retrying a refused grant every minute fires nothing and says nothing; off,
        # the triggers show they stopped, and the card says to reconnect (#1984).
        await triggers.disable_polled(
            organization_id=grant.organization_id,
            event_source=source,
            reason="mailbox_access_revoked",
            connection_id=grant.id,
        )
        return 0
    if read is None:
        return 0
    if read.unreadable:
        await triggers.disable_polled(
            organization_id=grant.organization_id,
            event_source=source,
            reason="mailbox_folder_unreadable",
            connection_id=grant.id,
            places=read.unreadable,
        )
        if source == "outlook":
            await workflows.disable_unreadable(
                organization_id=grant.organization_id, places=read.unreadable
            )
    stored = (grant.poll_cursor or {}).get("trigger_announced")
    cutoff = datetime.now(UTC) - timedelta(minutes=30)
    announced: dict[str, str] = {}
    if isinstance(stored, dict):
        for key, value in stored.items():
            if isinstance(key, str) and isinstance(value, str):
                try:
                    stamp = datetime.fromisoformat(value)
                except ValueError:
                    continue
                if stamp.tzinfo is not None and stamp >= cutoff:
                    announced[key] = value
    previous_cursor = grant.poll_cursor or {}
    seen = trigger_dedupe.read_poll_receipts(previous_cursor.get("trigger_delivery_receipts"))
    batch = await triggers.prepare_polled_fires(
        organization_id=grant.organization_id,
        event_source=source,
        events=read.events,
        announced=announced,
        source_admissions=source_admissions,
        seen_deliveries=seen,
    )
    read.cursor["trigger_announced"] = announced
    for decision in batch.decisions:
        await triggers.queue_fire(
            decision.trigger_id,
            organization_id=grant.organization_id,
            event_context=decision.event_context,
            source_policy_id=decision.source_policy_id,
        )
    # The workflows listening to this mailbox, in the same transaction as the fires
    # and the cursor: a run is admitted and its message recorded, or neither, and a
    # run the organization had no room for keeps the cursor where it was.
    # Only the mailboxes': workflows have a Gmail and an Outlook trigger, not one for
    # the other polled sources.
    admitted_every_run = source not in ("gmail", "outlook") or await workflows.receive_polled_email(
        organization_id=grant.organization_id, source=source, events=read.events
    )
    # In the fires' own transaction: the cursor moves exactly when the fires for
    # what it read are queued, so a crash re-reads the window - which the
    # delivery-id claim then dedups - rather than dropping a polled message that,
    # unlike a webhook, no provider will ever resend. A poll some workflow had no
    # room to admit a run for keeps its place and reads the same window again.
    if admitted_every_run and not batch.throttled:
        read.cursor.pop("trigger_delivery_receipts", None)
        await McpConnectionService(db).store_poll_cursor(grant, cursor=read.cursor)
    else:
        if batch.throttled or previous_cursor.get("trigger_delivery_receipts"):
            await McpConnectionService(db).store_poll_cursor(
                grant,
                cursor={
                    **previous_cursor,
                    "trigger_announced": announced,
                    "trigger_delivery_receipts": sorted(seen),
                },
            )
        logger.warning("portal_poll_cursor_retained", extra={"grant_id": str(grant.id)})
    return len(batch.decisions)


async def poll_portal_grants() -> None:
    """Heartbeat: read the connected accounts nobody pushes to, and fire what arrived.

    The `poll-portal-grants` schedule, beside `check_agent_triggers`, and the one
    that makes a polled portal a delivery mechanism
    rather than a second kind of trigger. Gmail pushes nothing without a Cloud
    Pub/Sub topic and a registration that expires weekly, so this asks - each connected mailbox on its own interval, a minute unless
    set otherwise, one request per read - and hands whatever it finds to the
    same match-then-fire path a webhook delivery takes.

    Each mailbox owns a transaction advisory lock until its cursor and queued
    fires commit. Its credential row remains available to independent OAuth
    refreshes. A failed mailbox rolls back its partial work in a savepoint and
    advances its retry timestamp without preventing other tenants from polling.

    **The cursor advances in the transaction that queues the fires.** In any
    other order a crash between the two either loses every message the poll
    read - the cursor says they were handled and nothing handled them - or fires
    them twice. Together, a crash re-reads them, which the delivery-id claim then
    dedups: at-least-once, with the duplicate suppressed, never a silent hole.
    """
    from app.services.mcp_connection import McpConnectionService
    from app.services.portal_catalog import CATALOG, DeliveryMode

    polled_keys = [entry.key for entry in CATALOG if entry.delivery is DeliveryMode.POLLING]
    if not polled_keys:
        return
    # The dedupe claim is what keeps a re-read message from firing twice, and only
    # the API lifespan configures its module - a different process. Unconfigured it
    # fails open, which here is exactly the duplicate spend it exists to stop.
    await _ensure_trigger_dedupe()
    queued = 0
    async with get_worker_db_context() as db:
        candidates = await McpConnectionService(db).portal_poll_candidates(portal_keys=polled_keys)
    for connection_id in candidates:
        async with get_worker_db_context() as db:
            connections = McpConnectionService(db)
            grant = await connections.claim_grant_to_poll(
                connection_id=connection_id, portal_keys=polled_keys
            )
            if grant is None:
                continue
            if grant.purpose == "account":
                from app.services.integrations import poll_account

                try:
                    async with db.begin_nested():
                        queued += await poll_account(db, grant)
                except Exception:
                    logger.exception(
                        "native_account_poll_failed", extra={"connection_id": str(connection_id)}
                    )
                    await connections.record_poll_processing_failure(connection_id)
                continue
            portal_key = grant.portal_key
            source = _polled_source(portal_key)
            if source is None:
                await connections.record_poll_processing_failure(connection_id)
                continue
            try:
                async with db.begin_nested():
                    took = await _poll_one_grant(db, grant, source)
                queued += took
            except Exception:
                logger.exception(
                    "portal_poll_grant_failed",
                    extra={"portal_key": portal_key, "connection_id": str(connection_id)},
                )
                await connections.record_poll_processing_failure(connection_id)
    logger.info("portal_poll", extra={"queued": queued})


async def _ensure_trigger_dedupe() -> None:
    """Hand the delivery dedupe a Redis in this worker process, once.

    The worker is not the API process, so the lifespan's `configure` never
    reaches it, and an unconfigured claim fails open - a rolled-back poll would
    then re-fire the same message on the next tick. The client lives for the
    worker process.
    """
    from app.clients.redis import RedisClient
    from app.services import rate_limit, trigger_dedupe

    if trigger_dedupe.is_configured():
        return
    client = RedisClient()
    await client.connect()
    trigger_dedupe.configure(client)
    rate_limit.configure(client)


async def sweep_sandbox_operations() -> None:
    """Drop sandbox operations older than the retention window.

    A sandbox is reaped half an hour after it goes idle and its files may be swept
    by the service's own TTL, so a log that outlived the answer to "what happened
    here" by years would be a growing table nobody reads. Daily rather than hourly:
    the window is thirty days, so the exact hour a row leaves is not a fact anybody
    depends on, and a delete over a month-old boundary is cheap when it runs once.
    """
    from datetime import timedelta

    from app.db.models.sandbox_operation import OPERATION_RETENTION_DAYS
    from app.repositories import sandbox_operation_repo

    cutoff = datetime.now(UTC) - timedelta(days=OPERATION_RETENTION_DAYS)
    async with get_worker_db_context() as db:
        removed = await sandbox_operation_repo.delete_older_than(db, cutoff=cutoff)
    logger.info("sandbox_log_swept", extra={"removed": removed, "days": OPERATION_RETENTION_DAYS})


def _polled_source(portal_key: str | None) -> str | None:
    """The `event_source` a portal's presets fire through, or `None` for no portal.

    Read off the catalog rather than assumed from the key, because they are not the
    same word: the portal is `google` and the source is `gmail`, the portal
    `microsoft` and the source `outlook`.
    """
    from app.services.portal_catalog import get_portal

    portal = None if portal_key is None else get_portal(portal_key)
    return None if portal is None else portal.event_source


async def fire_trigger(fire: FireTrigger) -> TriggerFireResult:
    """One fired run: run the agent this trigger fires, as its creator.

    Reached from every door - the scheduled check with no `event_context`, an
    inbound event or a polled portal with the rendered context, the run-now
    button - so every kind runs in this one capped, isolated job on the agent
    pool rather than the event kind running in the API process.

    `claimed_at` is the `fire_in_flight_since` the scheduled claim stamped,
    handed back to `fire` as this fire's claim ticket, so the marker is cleared
    only while it still belongs to this claim - a fire that outran the lease must
    not clear the marker a newer claim set. Only the scheduled path sets it; an
    event or manually triggered fire has none and leaves any marker for the lease.
    """
    from app.services.agent_trigger import AgentTriggerService

    async with get_worker_db_context() as db:
        return await AgentTriggerService(db).fire_job(fire)


async def deliver_routine_answer(payload: DeliverRoutineAnswer) -> None:
    """A retryable console handoff, without repeating a model or external action."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.core.exceptions import DatabaseError
    from app.services.agent_trigger import AgentTriggerService

    try:
        async with get_worker_db_context() as db:
            await AgentTriggerService(db).deliver_resumed_answer(
                payload.organization_id, payload.run_id
            )
    except SQLAlchemyError as error:
        raise DatabaseError(
            message="The routine answer could not be saved. Retry its delivery.",
            details={"run_id": payload.run_id},
        ) from error
