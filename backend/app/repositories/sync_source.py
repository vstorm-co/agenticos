"""Sync source repository (PostgreSQL async).

Contains database operations for SyncSource entities.
"""

from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, exists, func, literal_column, or_, select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.sync_source import SyncSource


async def get_by_id(db: AsyncSession, source_id: UUID) -> SyncSource | None:
    """Get a sync source by ID."""
    return await db.get(SyncSource, source_id)


async def lock(db: AsyncSession, source_id: UUID) -> SyncSource | None:
    """The source as committed, its row held until the transaction ends.

    `FOR NO KEY UPDATE`: enough to keep another transaction from repointing or
    deleting the source, and weak enough that a sync still inserting a run or a
    document claim that references it does not queue behind this.

    A caller also inserting rows referencing the organization or a user takes
    those first (`CollectionAccessService._hold_source`).
    """
    result = await db.execute(
        select(SyncSource)
        .where(SyncSource.id == source_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def hold_key_share(db: AsyncSession, source_ids: Collection[UUID]) -> set[UUID]:
    """Which of these sources exist, each held `FOR KEY SHARE` until the transaction ends.

    What a claim naming the source takes for its foreign key, taken before it: a
    deletion in flight is waited for, and the source is then missing here instead
    of failing the claim.
    """
    rows = await db.scalars(
        select(SyncSource.id)
        .where(SyncSource.id.in_(source_ids))
        .order_by(SyncSource.id)
        .with_for_update(read=True, key_share=True)
    )
    return set(rows.all())


async def get_all(
    db: AsyncSession,
    *,
    organization_id: UUID | None = None,
    collection_name: str | None = None,
    knowledge_base_id: UUID | None = None,
    is_active: bool | None = None,
    for_update: bool = False,
) -> list[SyncSource]:
    """List sync sources with optional org, collection, base and active filters."""
    query = select(SyncSource)
    if organization_id is not None:
        query = query.where(SyncSource.organization_id == organization_id)
    if collection_name is not None:
        query = query.where(SyncSource.collection_name == collection_name)
    if knowledge_base_id is not None:
        query = query.where(SyncSource.knowledge_base_id == knowledge_base_id)
    if is_active is not None:
        query = query.where(SyncSource.is_active == is_active)
    query = query.order_by(SyncSource.created_at.desc())
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(query)
    return list(result.scalars().all())


async def list_for_knowledge_bases(
    db: AsyncSession, knowledge_base_ids: list[UUID]
) -> list[SyncSource]:
    """Every organization's sync sources syncing into any of these knowledge bases.

    Unfiltered by organization on purpose: the caller has already decided which
    bases it may read (`CollectionAccessService`), and a source is that base's
    by the id it records (#2551).
    """
    if not knowledge_base_ids:
        return []
    result = await db.execute(
        select(SyncSource).where(SyncSource.knowledge_base_id.in_(knowledge_base_ids))
    )
    return list(result.scalars().all())


async def get_due_for_sync(db: AsyncSession) -> list[SyncSource]:
    """Active scheduled sources that are due for sync, of knowledge bases not archived."""
    now = datetime.now(UTC)
    query = select(SyncSource).where(
        SyncSource.is_active == True,  # noqa: E712
        SyncSource.schedule_minutes.isnot(None),
        SyncSource.collection_name.isnot(None),
        SyncSource.knowledge_base_id.isnot(None),
        _base_not_archived(),
    )
    result = await db.execute(query)
    sources = list(result.scalars().all())
    return [
        s
        for s in sources
        if s.schedule_minutes is not None
        and (
            s.last_sync_at is None or s.last_sync_at + timedelta(minutes=s.schedule_minutes) <= now
        )
    ]


async def any_due_for_sync(db: AsyncSession) -> bool:
    """Whether `get_due_for_sync` would find anything - one `EXISTS`, no row loaded.

    The worker asks this every minute in its own process (`dispatch_due_syncs`),
    where loading every scheduled source with its configuration to answer a
    yes-or-no question would put each tenant's sources in that process's memory.
    """
    due = or_(
        SyncSource.last_sync_at.is_(None),
        SyncSource.last_sync_at
        + literal_column("interval '1 minute'") * SyncSource.schedule_minutes
        <= func.now(),
    )
    query = select(
        select(SyncSource.id)
        .where(
            SyncSource.is_active == True,  # noqa: E712
            SyncSource.schedule_minutes.isnot(None),
            SyncSource.collection_name.isnot(None),
            SyncSource.knowledge_base_id.isnot(None),
            _base_not_archived(),
            due,
        )
        .exists()
    )
    return bool(await db.scalar(query))


async def create(
    db: AsyncSession,
    *,
    name: str,
    connector_type: str,
    config: dict[str, object],
    organization_id: UUID,
    collection_name: str | None = None,
    knowledge_base_id: UUID | None = None,
    secret_id: UUID | None = None,
    organizational_unit: str | None = None,
    sync_mode: str = "new_only",
    schedule_minutes: int | None = None,
    created_by_user_id: UUID | None = None,
) -> SyncSource:
    """Create a new sync source configuration."""
    source = SyncSource(
        name=name,
        connector_type=connector_type,
        organization_id=organization_id,
        collection_name=collection_name,
        knowledge_base_id=knowledge_base_id,
        config=config,
        secret_id=secret_id,
        organizational_unit=organizational_unit,
        sync_mode=sync_mode,
        schedule_minutes=schedule_minutes,
        created_by_user_id=created_by_user_id,
    )
    db.add(source)
    await db.flush()
    return source


async def update(
    db: AsyncSession,
    source_id: UUID,
    **updates: object,
) -> SyncSource | None:
    """Update a sync source with the given fields.

    A key that is present is written, `None` included. "Not provided" is a key
    that is absent, which is what `app/db/updates.py` already decided before
    calling: it keeps an explicit `None` for a nullable column and drops one a
    `NOT NULL` column would refuse.

    This used to skip every `None`, which made a nullable column unclearable -
    `{"secret_id": null}` answered 200 and left the old credential attached, so a
    source could not be detached from a vault secret through the API at all
    (#937).
    """
    source = await db.get(SyncSource, source_id)
    if not source:
        return None
    for key, value in updates.items():
        if hasattr(source, key):
            setattr(source, key, value)
    await db.flush()
    return source


async def delete(db: AsyncSession, source_id: UUID) -> bool:
    """Delete a sync source by ID. Returns True if deleted."""
    source = await db.get(SyncSource, source_id)
    if not source:
        return False
    await db.delete(source)
    await db.flush()
    return True


async def update_sync_status(
    db: AsyncSession,
    source_id: UUID,
    *,
    expected_knowledge_base_id: UUID | None,
    last_sync_at: datetime,
    last_sync_status: str,
    last_error: str | None = None,
    sync_state: dict[str, str] | None = None,
    credential_refused: bool | None = None,
) -> SyncSource | None:
    """Update status only while the source still records this attempt's target.

    `sync_state` is written when given and kept when not: only a clean run
    records one, and a failed run must leave the last clean one in place.
    `credential_refused` True keeps the first time it was refused, False clears
    it and None leaves it alone.
    """
    values: dict[str, object] = {
        "last_sync_at": last_sync_at,
        "last_sync_status": last_sync_status,
        "last_error": last_error,
    }
    if sync_state is not None:
        values["sync_state"] = sync_state
    if credential_refused is True:
        values["credential_refused_at"] = func.coalesce(
            SyncSource.credential_refused_at, func.now()
        )
    elif credential_refused is False:
        values["credential_refused_at"] = None
    result = await db.execute(
        sql_update(SyncSource)
        .where(
            SyncSource.id == source_id,
            SyncSource.knowledge_base_id.is_not_distinct_from(expected_knowledge_base_id),
        )
        .values(**values)
        .returning(SyncSource)
        .execution_options(populate_existing=True)
    )
    await db.flush()
    return result.scalar_one_or_none()


def _base_not_archived() -> ColumnElement[bool]:
    return ~exists().where(
        KnowledgeBase.id == SyncSource.knowledge_base_id, KnowledgeBase.archived_at.isnot(None)
    )
