"""Audit log repository (PostgreSQL async)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    DateTime,
    String,
    Text,
    Uuid,
    and_,
    case,
    cast,
    func,
    literal,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import UserDefinedType

from app.db.models.audit_checkpoint import AppAdminAuditCheckpoint
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.organization import OrganizationMember
from app.db.models.user import User


async def installed_skill_keys(db: AsyncSession, *, organization_id: UUID) -> set[str]:
    """Installation receipts survive skill deletion, so upgrades respect retirement."""
    keys = await db.scalars(
        select(AppAdminAuditLog.details["key"].astext)
        .where(
            AppAdminAuditLog.organization_id == organization_id,
            AppAdminAuditLog.action == "skill.installed",
        )
        .distinct()
    )
    return {key for key in keys if key is not None}


async def has_skill_installation(
    db: AsyncSession, *, organization_id: UUID, skill_id: UUID, key: str
) -> bool:
    """Match the receipt to this row, never a deleted skill sharing its name."""
    found = await db.scalar(
        select(AppAdminAuditLog.id)
        .where(
            AppAdminAuditLog.organization_id == organization_id,
            AppAdminAuditLog.action == "skill.installed",
            AppAdminAuditLog.target_type == "skill",
            AppAdminAuditLog.target_id == str(skill_id),
            AppAdminAuditLog.details["key"].astext == key,
        )
        .limit(1)
    )
    return found is not None


async def has_bundled_context_installation(
    db: AsyncSession, *, organization_id: UUID, key: str
) -> bool:
    return (
        await db.scalar(
            select(AppAdminAuditLog.id)
            .where(
                AppAdminAuditLog.organization_id == organization_id,
                AppAdminAuditLog.action == "context.library_installed",
                AppAdminAuditLog.details["key"].astext == key,
            )
            .limit(1)
        )
        is not None
    )


async def list_for_org(
    db: AsyncSession,
    *,
    organization_id: UUID,
    skip: int = 0,
    limit: int = 50,
) -> list[AppAdminAuditLog]:
    """One organization's audit entries, newest first."""
    result = await db.execute(
        select(AppAdminAuditLog)
        .where(AppAdminAuditLog.organization_id == organization_id)
        .order_by(AppAdminAuditLog.created_at.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(result.scalars().all())


async def count_for_org(db: AsyncSession, *, organization_id: UUID) -> int:
    result = await db.scalar(
        select(func.count())
        .select_from(AppAdminAuditLog)
        .where(AppAdminAuditLog.organization_id == organization_id)
    )
    return result or 0


async def list_in_window_for_org(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    until: datetime,
    limit: int,
) -> tuple[list[AppAdminAuditLog], int]:
    """One organization's entries in a closed date window, newest first, and the
    total in that window.

    The total is `count(*) OVER()` on the same statement as the rows, not a
    separate query: the caller caps the fetch at `limit` and refuses above the
    total, and two statements under READ COMMITTED could see different snapshots -
    a count of 10,000 then a select over 10,001 - so the export would truncate to
    the cap where it promised to refuse. A window function is evaluated before the
    LIMIT, so the total is the whole match and the rows are its first `limit`, from
    one snapshot.
    """
    where = (
        AppAdminAuditLog.organization_id == organization_id,
        AppAdminAuditLog.created_at >= since,
        AppAdminAuditLog.created_at <= until,
    )
    result = await db.execute(
        select(AppAdminAuditLog, func.count().over().label("total"))
        .where(*where)
        .order_by(AppAdminAuditLog.created_at.desc())
        .limit(limit)
    )
    rows = result.all()
    total = rows[0].total if rows else 0
    return [row[0] for row in rows], total


async def distinct_organization_ids(db: AsyncSession) -> list[UUID | None]:
    """Every chain the log holds - one organization id per chain, and `None` for
    the deployment-wide chain when it has any entries. This is the set
    `audit-verify` walks when no organization is named."""
    result = await db.execute(select(AppAdminAuditLog.organization_id).distinct())
    return list(result.scalars().all())


async def chain_for_org(
    db: AsyncSession, *, organization_id: UUID | None
) -> list[AppAdminAuditLog]:
    """One chain's entries in the order they link - `seq` ascending. `None` reads
    the deployment-wide chain, whose entries carry no organization."""
    condition = (
        AppAdminAuditLog.organization_id.is_(None)
        if organization_id is None
        else AppAdminAuditLog.organization_id == organization_id
    )
    result = await db.execute(
        select(AppAdminAuditLog).where(condition).order_by(AppAdminAuditLog.seq.asc())
    )
    return list(result.scalars().all())


async def checkpoint_for_org(
    db: AsyncSession, *, organization_id: UUID | None
) -> AppAdminAuditCheckpoint | None:
    """This chain's high-water mark, or None if it has never been checkpointed.
    `None` reads the deployment-wide chain's checkpoint."""
    condition = (
        AppAdminAuditCheckpoint.organization_id.is_(None)
        if organization_id is None
        else AppAdminAuditCheckpoint.organization_id == organization_id
    )
    result = await db.execute(select(AppAdminAuditCheckpoint).where(condition))
    return result.scalar_one_or_none()


async def distinct_checkpoint_organization_ids(db: AsyncSession) -> list[UUID | None]:
    """Every organization that has a checkpoint - the set `audit-verify` adds so a
    chain deleted whole (no entries left, but a checkpoint remaining) is still
    walked."""
    result = await db.execute(select(AppAdminAuditCheckpoint.organization_id).distinct())
    return list(result.scalars().all())


class _PgType(UserDefinedType):
    """A PostgreSQL type named only to cast to it."""

    cache_ok = True

    def __init__(self, name: str) -> None:
        self.name = name

    def get_col_spec(self, **_kw: object) -> str:
        return self.name


_XID8 = _PgType("xid8")
_PG_SNAPSHOT = _PgType("pg_snapshot")


ERASURE_TRANSACTION = "transaction"
"""The key in a memory erasure's audit details naming its cluster and transaction."""

ERASURE_FINISHED = "finished_at"
"""The key in a memory erasure's audit details holding when its deletes were done."""

# Transaction ids are only meaningful within one database boot. Public catalog data
# identifies that boot even when managed PostgreSQL refuses control-file access.


async def erasure_marks(db: AsyncSession) -> dict[str, str]:
    """What a memory erasure records once its deletes are done, for `memory_erased_since`."""
    transaction, finished = (
        await db.execute(
            select(
                func.agenticos_memory_cluster()
                .concat("/")
                .concat(cast(func.pg_current_xact_id(), Text)),
                cast(func.clock_timestamp(), Text),
            )
        )
    ).one()
    return {ERASURE_FINISHED: str(finished), ERASURE_TRANSACTION: str(transaction)}


async def current_snapshot(db: AsyncSession) -> str:
    """The transactions committed now, as a run records them when its row is inserted."""
    snapshot = (await db.execute(select(func.agenticos_memory_snapshot()))).scalar_one()
    return str(snapshot)


def _memory_erasures(user_id: UUID | None, agent_id: UUID | None) -> list:
    erased = []
    if agent_id is not None:
        erased.append(
            and_(
                AppAdminAuditLog.action == "memory.agent.cleared",
                AppAdminAuditLog.target_id == str(agent_id),
            )
        )
    if user_id is not None:
        erased.append(
            and_(
                AppAdminAuditLog.action == "memory.person.forgotten",
                AppAdminAuditLog.target_id == str(user_id),
            )
        )
    return erased


async def memory_erased_since(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID | None,
    agent_id: UUID | None,
    since: datetime,
    snapshot: str | None = None,
) -> bool:
    """Whether this person's memory, or this agent's, was erased after `since`.

    An erasure writes the trail as it commits, so this is the cutoff a queued read of an
    older conversation must respect: the transcript outlives the erasure, and reading it
    again would put back what the person was just told is gone. Only the erasures of
    the person and the agent given are asked about; with neither there is nothing to ask.

    An erasure's entry is dated when its transaction began, so one still committing when
    the reader began is dated before `since` although the reader saw what it removed.
    `snapshot`, the transactions committed when the reader began, catches it: an
    erasure whose transaction is not in it counts as later, whatever its date. A
    snapshot from a previous database boot cannot authorize a memory write. Legacy
    runs without snapshots are fenced by any relevant erasure, regardless of date.
    """
    erased = _memory_erasures(user_id, agent_id)
    if not erased:
        return False
    later = AppAdminAuditLog.created_at > since
    cluster, _, visible = (snapshot or "").partition("/")
    if visible:
        current_cluster = await db.scalar(select(func.agenticos_memory_cluster()))
        if cluster != current_cluster:
            # A restart or restore invalidates transaction visibility from an old run.
            return True
    else:
        # A legacy run has no commit-order evidence; any erasure fences its writes.
        later = literal(True)
    if visible:
        transaction = AppAdminAuditLog.details[ERASURE_TRANSACTION].astext
        # A CASE, so the id is cast only once its cluster is known to be this one.
        uncommitted = case(
            (
                func.split_part(transaction, "/", 1) == cluster,
                ~func.pg_visible_in_snapshot(
                    cast(func.split_part(transaction, "/", 2), _XID8),
                    cast(literal(visible), _PG_SNAPSHOT),
                ),
            ),
            else_=False,
        )
        later = or_(later, uncommitted)
    found = await db.scalar(
        select(AppAdminAuditLog.id)
        .where(AppAdminAuditLog.organization_id == organization_id, later, or_(*erased))
        .limit(1)
    )
    return found is not None


async def latest_memory_erasure(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> datetime | None:
    """When this person's memory in this organization was last erased, if ever.

    The later of the entry's date, from the app's clock, and the database's clock once
    the deletes were done, which is the clock a message is dated on: what the person
    wrote while it ran counts as before it, whatever the two clocks disagree by.
    """
    finished = cast(AppAdminAuditLog.details[ERASURE_FINISHED].astext, DateTime(timezone=True))
    return await db.scalar(
        select(func.max(func.greatest(AppAdminAuditLog.created_at, finished))).where(
            AppAdminAuditLog.organization_id == organization_id,
            or_(*_memory_erasures(user_id, None)),
        )
    )


async def latest_member_actions(
    db: AsyncSession, *, organization_id: UUID, user_ids: list[UUID]
) -> dict[UUID, datetime]:
    """Latest audited action in this organization, excluding impersonated actions.

    This is not a visit or sign-in timestamp. Only actors on the requested
    member page are included; activity in another organization never leaks.
    """
    if not user_ids:
        return {}
    rows = await db.execute(
        select(AppAdminAuditLog.actor_user_id, func.max(AppAdminAuditLog.created_at))
        .where(
            AppAdminAuditLog.organization_id == organization_id,
            AppAdminAuditLog.actor_user_id.in_(user_ids),
            AppAdminAuditLog.impersonator_user_id.is_(None),
        )
        .group_by(AppAdminAuditLog.actor_user_id)
    )
    return dict(rows.all())


def _about_accounts(
    *, user_id: UUID | None, organization_id: UUID | None, actions: tuple[str, ...]
) -> list[ColumnElement[bool]]:
    """Entries without an organization about one person, or about an organization's members."""
    if user_id is not None:
        actor_in = AppAdminAuditLog.actor_user_id == user_id
        target_in = AppAdminAuditLog.target_id == str(user_id)
        reused_in = AppAdminAuditLog.details["session_user_id"].astext == str(user_id)
    else:
        members = select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id == organization_id
        )
        actor_in = AppAdminAuditLog.actor_user_id.in_(members)
        target_in = AppAdminAuditLog.target_id.in_(
            select(cast(OrganizationMember.user_id, String)).where(
                OrganizationMember.organization_id == organization_id
            )
        )
        reused_in = AppAdminAuditLog.details["session_user_id"].astext.in_(
            select(cast(OrganizationMember.user_id, String)).where(
                OrganizationMember.organization_id == organization_id
            )
        )
    return [
        AppAdminAuditLog.organization_id.is_(None),
        AppAdminAuditLog.action.in_(actions),
        or_(
            actor_in,
            and_(AppAdminAuditLog.target_type == "user", target_in),
            and_(AppAdminAuditLog.action == "session.refresh_token_reused", reused_in),
        ),
    ]


async def list_account_activity(
    db: AsyncSession,
    *,
    actions: tuple[str, ...],
    user_id: UUID | None = None,
    organization_id: UUID | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[tuple[AppAdminAuditLog, UUID, str | None]], int]:
    """Account entries for one person, or for an organization's current members, newest first.

    Exactly one of `user_id` and `organization_id` is given. Each entry comes with
    the account it is about - the user it names, else who acted - and that
    account's address.
    """
    where = _about_accounts(user_id=user_id, organization_id=organization_id, actions=actions)
    subject = case(
        (
            AppAdminAuditLog.action == "session.refresh_token_reused",
            cast(AppAdminAuditLog.details["session_user_id"].astext, Uuid),
        ),
        (AppAdminAuditLog.target_type == "user", cast(AppAdminAuditLog.target_id, Uuid)),
        else_=AppAdminAuditLog.actor_user_id,
    )
    rows = await db.execute(
        select(AppAdminAuditLog, subject, User.email)
        .outerjoin(User, User.id == subject)
        .where(*where)
        .order_by(AppAdminAuditLog.created_at.desc(), AppAdminAuditLog.seq.desc())
        .offset(skip)
        .limit(limit)
    )
    total = await db.scalar(select(func.count()).select_from(AppAdminAuditLog).where(*where))
    return [(entry, about, email) for entry, about, email in rows], total or 0
