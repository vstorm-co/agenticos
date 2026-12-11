"""Audit log helpers for recording privileged actions."""

import hashlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable, Iterable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.locks import LockScope, hold_subject
from app.db.models.audit_checkpoint import AppAdminAuditCheckpoint
from app.db.models.audit_log import AppAdminAuditLog

logger = logging.getLogger(__name__)

# The lock subject for entries that belong to no organization - deployment-wide
# actions with no tenant: a deployment settings change, an impersonation starting
# or ending, and app-admin user management. (The expiry sweep and the RAG shell
# commands have a null *actor* but still carry their row's organization, so they
# chain under that tenant, not here.) `hold_subject` takes a UUID, and the all-zeros
# one is not a real organization's id, so it names the deployment-wide chain without
# colliding with any tenant's (#1622).
_DEPLOYMENT_CHAIN = uuid.UUID(int=0)

_impersonator_id: ContextVar[UUID | None] = ContextVar("audit_impersonator_id", default=None)
"""The administrator acting behind the current request's subject, or None.

Set by the auth dependency when the access token carries an `act` claim, read by
:func:`record_audit`. A context variable rather than an argument threaded through
every call site because the actor behind an impersonated request is a property of
the request, not of the mutation - and every service that records an action would
otherwise have to learn to carry it. Each request runs in its own task, so the
value is isolated to that request and its background children (#943).
"""


_api_key: ContextVar[dict[str, str | bool] | None] = ContextVar("audit_api_key", default=None)
"""The organization API key the current request authenticated with, or None.

Set by the auth dependency for a key-authenticated request and folded into every
audit entry's `details` as `via_api_key`, for the reason the impersonator is a
context variable: which credential acted is a property of the request (#1794).
Only the id and the visible prefix - never anything that could be used as the key.
"""


_acting_trigger: ContextVar[dict[str, str] | None] = ContextVar(
    "audit_acting_trigger", default=None
)
"""The trigger whose fire is running, when it acts as its creator, or None (#2027).

Folded into every audit entry the fire records as `via_trigger`, so the trail says
"trigger X, acting as member Y" rather than only "member Y" - the actor column
is the creator, and without this a mailbox the agent read at 7am reads as the
creator having done it at their desk. Set for the fire's own task only.
"""


def set_acting_trigger(trigger_id: UUID, acting_as: UUID) -> None:
    """Record that this task is a trigger's fire acting as its creator, for the audit trail."""
    _acting_trigger.set({"id": str(trigger_id), "acting_as": str(acting_as)})


def set_api_key(
    api_key_id: UUID, prefix: str, *, assistant: str | None = None, ai_client: bool = False
) -> None:
    """Record which organization key this request authenticated with, for the audit trail.

    `assistant` names the in-app assistant whose run key it is, so an entry says the
    Architect acted for the person rather than reading as the person at their desk.
    `ai_client` marks a key an AI client was granted over OAuth, for the same reason.
    """
    entry: dict[str, str | bool] = {"id": str(api_key_id), "prefix": prefix}
    if assistant is not None:
        entry |= {"name": assistant, "internal": True}
    if ai_client:
        entry |= {"ai_client": True}
    _api_key.set(entry)


def set_impersonator(impersonator_id: UUID | None) -> None:
    """Record who is acting behind this request's subject, for the audit trail."""
    _impersonator_id.set(impersonator_id)


def current_impersonator() -> UUID | None:
    """The administrator acting behind this request's subject, or None.

    Used when minting a token so a nested impersonation keeps naming the human
    who started the chain rather than the account one hop up it (#943).
    """
    return _impersonator_id.get()


def chain_hash(
    *,
    prev_hash: str | None,
    actor_user_id: UUID | None,
    impersonator_user_id: UUID | None,
    organization_id: UUID | None,
    action: str,
    target_type: str | None,
    target_id: str | None,
    details: dict[str, Any] | None,
    ip_address: str | None,
    created_at: datetime,
) -> str:
    """The hash that links one audit entry to the previous one in its chain.

    `SHA-256(prev_hash || canonical fields)`: the previous entry's hash folded in,
    so changing an earlier entry, or reordering, inserting or deleting one from the
    middle, diverges every hash after it - which is what `agenticos cmd audit-verify`
    detects. Dropping the newest entries or a whole organization's chain is the case
    it cannot see on its own, since the survivors stay internally consistent. The
    one definition, imported by `record_audit`, the backfill migration and the
    verifier alike, because three copies of a hash function are three chances for
    them to disagree and call an untampered trail broken.

    `created_at` is normalized to UTC and the payload is sorted, so the string
    hashed is the same whether the value was just built in Python or read back
    from the column. `id` and `seq` are deliberately left out: both are metadata,
    not the record of what happened. Reordering entries is still caught, because
    the verifier walks in `seq` order and a changed order makes an entry's stored
    `prev_hash` disagree with the one the walk now arrives from; what excluding
    `seq` leaves undetected is renumbering it without changing the order, which
    changes nothing the trail attests to. `id` is a random handle the verifier
    reports a break against, not part of the action it records. Neither is
    available before the row is flushed, either, where the hash is built.
    """
    payload = {
        "prev_hash": prev_hash,
        "actor_user_id": str(actor_user_id) if actor_user_id is not None else None,
        "impersonator_user_id": (
            str(impersonator_user_id) if impersonator_user_id is not None else None
        ),
        "organization_id": str(organization_id) if organization_id is not None else None,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "details": details,
        "ip_address": ip_address,
        "created_at": created_at.astimezone(UTC).isoformat(),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


type DeferredAudit = Callable[[], Awaitable[None]]
"""An audit entry a step leaves for its caller to write once every notice is out."""


class DetailsHook(Protocol):
    """Reads what an organization's entry is about to record and answers what to add."""

    async def __call__(
        self,
        db: AsyncSession,
        *,
        organization_id: UUID,
        action: str,
        target_id: str | None,
        details: dict[str, Any],
    ) -> dict[str, Any] | None: ...


_details_hooks: list[DetailsHook] = []


def add_details_hook(hook: DetailsHook) -> None:
    """Have `hook` add to the details of every organization's entry from now on.

    For a layer above this one that reads entries back later and needs to know
    something about the moment they were written. A hook reads, takes no lock, and
    runs before the chain lock is taken.
    """
    if hook not in _details_hooks:
        _details_hooks.append(hook)


async def hold_housekeeping_then_audit(
    db: AsyncSession, *, organizations: Iterable[UUID], audit_organization_id: UUID | None
) -> None:
    """Take the housekeeping lock of each organization, then the audit chain, until commit.

    `HousekeepingService.reconsider` takes an organization's housekeeping lock
    whenever the resource still has an open finding, and `record_keep` holds it
    while it writes its audit entry. A change that writes its audit entry and
    then reconsiders takes the two the other way round, and two such
    transactions in one organization deadlock. A change that both audits and
    reconsiders - itself or through what it cascades to - calls this before its
    first `record_audit`; `tests/test_housekeeping_lock_order.py` holds the
    sites to it. The organizations are taken in id order, so two changes judged
    in the same several cannot cross either.
    """
    for organization_id in sorted(set(organizations)):
        await hold_subject(db, LockScope.HOUSEKEEPING_PER_ORGANIZATION, organization_id)
    await hold_subject(
        db, LockScope.AUDIT_CHAIN_PER_ORG, audit_organization_id or _DEPLOYMENT_CHAIN
    )


async def record_audit(
    db: AsyncSession,
    *,
    actor_user_id: UUID | None,
    action: str,
    organization_id: UUID | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AppAdminAuditLog:
    """Persist an audit log entry within the caller's transaction.

    Returns the entry so the handful of call sites this plan (#1598) curates
    as genuinely security-sensitive - impersonation, an organization's own
    secrets and sandbox connections, an app admin's user management, and the
    deployment's own settings - can follow it with a
    `NotificationService.security_event`/`configuration_changed` write. Most
    callers ignore the return value; nothing about recording the entry itself
    changes for them.

    The write shares the request's session, so it commits or rolls back with the
    action it records: a failure to record propagates and rolls the mutation back
    rather than letting a privileged action land unaudited. The trail is
    load-bearing for the app-admin bypass story in `docs/governance.md`, so
    fail-open here would be a hole, not resilience. Swallowing the error also
    never achieved silence - `flush` leaves the session needing a rollback, so
    the request's commit raised `PendingRollbackError` and 500'd anyway.

    `actor_user_id` is `None` for the callers that have no actor: the approval
    expiry sweep, which records that *nobody* decided, and the stop of an agent run
    a workflow run's end leaves parked. It is required rather than
    defaulted, so passing no actor stays a deliberate act at each call site
    instead of the thing that happens when an argument is forgotten.

    The entry joins a per-organization tamper-evidence chain: it is appended under
    a lock on the organization's chain, links to the previous entry's hash, and
    carries its own (#1622). Serializing per organization is what stops two
    audited writes racing for the same head and forking it; the lock is held to
    the end of the request's transaction, so entries a single transaction records
    chain in the order they were written.

    That lock is transaction-scoped, so a caller must take it *after* the row locks
    of the mutation it records - which a single request does naturally, auditing at
    its end. A batch that audits several entries in one transaction must therefore
    do all its row work first and audit last (see `ApprovalService.expire_stale`):
    holding this chain lock while going on to lock another row lets a concurrent
    decision that holds that row and reaches for the same chain lock close an ABBA
    cycle Postgres has to abort.

    **That includes what a caller does with the entry afterwards.** The nine sites
    that follow this with `NotificationService.security_event` were writing a
    notification per recipient, each of which takes a key-share lock on that
    recipient's `users` row - after this chain lock, while `admin_update` takes
    every app admin's row exclusively, and `admin_delete` the deleted account's
    own, *before* reaching for the same chain. Two transactions, the same two
    locks, opposite orders (#1763). They now call
    `hold_security_audience` / `hold_configuration_audience` immediately before
    this, so the order is total: `users` rows first, the chain last.
    `tests/test_audit_lock_order.py` holds the remaining sites to it.
    """
    impersonator_id = _impersonator_id.get()
    impersonator = impersonator_id if impersonator_id != actor_user_id else None
    api_key = _api_key.get()
    if api_key is not None:
        details = {**(details or {}), "via_api_key": api_key}
    acting_trigger = _acting_trigger.get()
    if acting_trigger is not None:
        details = {**(details or {}), "via_trigger": acting_trigger}
    if organization_id is not None:
        for hook in _details_hooks:
            added = await hook(
                db,
                organization_id=organization_id,
                action=action,
                target_id=None if target_id is None else str(target_id),
                details=details or {},
            )
            if added:
                details = {**(details or {}), **added}
    # Before reading the head, not after: a lock taken afterwards serializes
    # nothing, because the head both writers read is already the same stale one.
    await hold_subject(db, LockScope.AUDIT_CHAIN_PER_ORG, organization_id or _DEPLOYMENT_CHAIN)
    head = await db.execute(
        select(AppAdminAuditLog.entry_hash)
        .where(AppAdminAuditLog.organization_id == organization_id)
        .order_by(AppAdminAuditLog.seq.desc())
        .limit(1)
    )
    prev_hash = head.scalar_one_or_none()
    normalized_target_id = str(target_id) if target_id is not None else None
    # Set here rather than left to the column default: the hash covers `created_at`,
    # and the default is applied by the database at flush, after the hash is built.
    created_at = datetime.now(UTC)
    entry = AppAdminAuditLog(
        actor_user_id=actor_user_id,
        impersonator_user_id=impersonator,
        action=action,
        organization_id=organization_id,
        target_type=target_type,
        target_id=normalized_target_id,
        details=details,
        ip_address=ip_address,
        created_at=created_at,
        prev_hash=prev_hash,
        entry_hash=chain_hash(
            prev_hash=prev_hash,
            actor_user_id=actor_user_id,
            impersonator_user_id=impersonator,
            organization_id=organization_id,
            action=action,
            target_type=target_type,
            target_id=normalized_target_id,
            details=details,
            ip_address=ip_address,
            created_at=created_at,
        ),
    )
    db.add(entry)
    await db.flush()

    # Advance this organization's checkpoint - the high-water mark `audit-verify`
    # compares against to catch a chain truncated from the end or deleted whole
    # (#1648). Under the same lock the append took, so it cannot race the head;
    # after the flush, because `seq` is the database's to assign. A trigger keeps
    # the row from moving backwards or being deleted, so it is a mark the
    # application's own database access cannot rewind.
    await db.execute(
        pg_insert(AppAdminAuditCheckpoint)
        .values(
            organization_id=organization_id,
            max_seq=entry.seq,
            entry_count=1,
            head_entry_hash=entry.entry_hash,
        )
        .on_conflict_do_update(
            constraint="app_admin_audit_checkpoints_organization_id_key",
            set_={
                "max_seq": entry.seq,
                "entry_count": AppAdminAuditCheckpoint.entry_count + 1,
                "head_entry_hash": entry.entry_hash,
                "updated_at": func.now(),
            },
        )
    )
    return entry
