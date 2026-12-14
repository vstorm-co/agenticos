"""CSV files imported into tables in the background: the row each one is tracked by."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.table_import import ImportState, TableImport

_UNFINISHED = (ImportState.UPLOADING.value, ImportState.RUNNING.value)


async def add(db: AsyncSession, row: TableImport) -> TableImport:
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def get(
    db: AsyncSession, import_id: UUID, *, organization_id: UUID, for_update: bool = False
) -> TableImport | None:
    query = select(TableImport).where(
        TableImport.id == import_id, TableImport.organization_id == organization_id
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(query)).scalar_one_or_none()


async def unfinished(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID
) -> TableImport | None:
    """The table's import still uploading or running; a table has at most one."""
    result = await db.execute(
        select(TableImport).where(
            TableImport.organization_id == organization_id,
            TableImport.table_id == table_id,
            TableImport.state.in_(_UNFINISHED),
        )
    )
    return result.scalar_one_or_none()


async def staged_bytes(db: AsyncSession, *, organization_id: UUID) -> int:
    """The file-storage bytes an organization's imports hold or have reserved.

    An unfinished import counts its whole declared size, since its parts are only ever
    that file's; an ended one counts what it received, until its parts are removed.
    """
    held = case(
        (TableImport.state.in_(_UNFINISHED), TableImport.size_bytes),
        else_=TableImport.received_bytes,
    )
    result = await db.execute(
        select(func.coalesce(func.sum(held), 0)).where(
            TableImport.organization_id == organization_id, TableImport.stored.is_(True)
        )
    )
    return int(result.scalar_one())


async def recent(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, limit: int
) -> Sequence[TableImport]:
    """The table's latest imports, newest first."""
    result = await db.execute(
        select(TableImport)
        .where(TableImport.organization_id == organization_id, TableImport.table_id == table_id)
        .order_by(TableImport.created_at.desc(), TableImport.id.desc())
        .limit(limit)
    )
    return result.scalars().all()


async def stale(
    db: AsyncSession, *, state: ImportState, before: datetime, limit: int
) -> Sequence[TableImport]:
    """Imports in `state` that nothing has moved since `before`, locked, oldest first.

    Skips rows another transaction holds: an upload or a batch writing one is live.
    """
    result = await db.execute(
        select(TableImport)
        .where(TableImport.state == state.value, TableImport.updated_at < before)
        .order_by(TableImport.updated_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return result.scalars().all()


async def ended_with_parts_of(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID
) -> Sequence[TableImport]:
    """A table's ended imports whose parts are still stored."""
    result = await db.execute(
        select(TableImport).where(
            TableImport.organization_id == organization_id,
            TableImport.table_id == table_id,
            TableImport.state.not_in(_UNFINISHED),
            TableImport.stored.is_(True),
        )
    )
    return result.scalars().all()


async def ended_with_parts(db: AsyncSession, *, limit: int) -> Sequence[TableImport]:
    """Ended imports whose parts are still stored, locked, for the sweep to remove."""
    result = await db.execute(
        select(TableImport)
        .where(TableImport.state.not_in(_UNFINISHED), TableImport.stored.is_(True))
        .order_by(TableImport.updated_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return result.scalars().all()


async def forget_ended_beyond(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, keep: int
) -> None:
    """Delete a table's ended imports past its newest `keep`, once their parts are gone."""
    newest = (
        select(TableImport.id)
        .where(
            TableImport.organization_id == organization_id,
            TableImport.table_id == table_id,
            TableImport.state.not_in(_UNFINISHED),
        )
        .order_by(TableImport.created_at.desc(), TableImport.id.desc())
        .limit(keep)
    )
    await db.execute(
        delete(TableImport).where(
            TableImport.organization_id == organization_id,
            TableImport.table_id == table_id,
            TableImport.state.not_in(_UNFINISHED),
            TableImport.stored.is_(False),
            TableImport.id.not_in(newest),
        )
    )
