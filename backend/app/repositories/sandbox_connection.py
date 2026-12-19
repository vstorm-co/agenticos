"""Data access for sandbox connections."""

from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.sandbox_connection import SandboxConnection


async def get(
    db: AsyncSession, connection_id: UUID, *, organization_id: UUID, for_update: bool = False
) -> SandboxConnection | None:
    """One connection, inside its organization.

    The scope is not decoration: without it a connection id from another tenant
    resolves, and what it resolves to is a host somebody else's agents run on.
    """
    stmt = select(SandboxConnection).where(
        SandboxConnection.id == connection_id,
        SandboxConnection.organization_id == organization_id,
    )
    if for_update:
        stmt = stmt.execution_options(populate_existing=True).with_for_update()
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def workspace_kind(
    db: AsyncSession, connection_id: UUID, *, organization_id: UUID
) -> str | None:
    """The committed provider kind, bypassing a previously resolved ORM identity."""
    return await db.scalar(
        select(SandboxConnection.kind).where(
            SandboxConnection.id == connection_id,
            SandboxConnection.organization_id == organization_id,
        )
    )


async def get_default(db: AsyncSession, *, organization_id: UUID) -> SandboxConnection | None:
    result = await db.execute(
        select(SandboxConnection).where(
            SandboxConnection.organization_id == organization_id,
            SandboxConnection.is_default.is_(True),
            SandboxConnection.is_active.is_(True),
        )
    )
    return result.scalar_one_or_none()


async def get_by_name(
    db: AsyncSession, *, organization_id: UUID, name: str
) -> SandboxConnection | None:
    result = await db.execute(
        select(SandboxConnection).where(
            SandboxConnection.organization_id == organization_id,
            SandboxConnection.name == name,
        )
    )
    return result.scalar_one_or_none()


async def list_for_organization(
    db: AsyncSession, *, organization_id: UUID
) -> list[SandboxConnection]:
    result = await db.execute(
        select(SandboxConnection)
        .where(SandboxConnection.organization_id == organization_id)
        .order_by(SandboxConnection.is_default.desc(), SandboxConnection.name)
    )
    return list(result.scalars().all())


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    name: str,
    kind: str,
    base_url: str | None = None,
    secret_id: UUID | None = None,
    default_runtime: str | None = None,
    secure_access: bool = False,
    is_default: bool = False,
) -> SandboxConnection:
    connection = SandboxConnection(
        organization_id=organization_id,
        name=name,
        kind=kind,
        base_url=base_url,
        secret_id=secret_id,
        default_runtime=default_runtime,
        secure_access=secure_access,
        is_default=is_default,
    )
    db.add(connection)
    await db.flush()
    await db.refresh(connection)
    return connection


async def update_connection(
    db: AsyncSession, *, connection: SandboxConnection, update_data: dict[str, Any]
) -> SandboxConnection:
    for field, value in update_data.items():
        setattr(connection, field, value)
    await db.flush()
    await db.refresh(connection)
    return connection


async def clear_default(
    db: AsyncSession, *, organization_id: UUID, except_id: UUID | None = None
) -> None:
    """Demote whichever connection is currently the default.

    One statement rather than a read-then-write per row: promoting a connection
    has to leave exactly one default behind, and a loop that fails in the middle
    leaves none or two.
    """
    statement = (
        update(SandboxConnection)
        .where(
            SandboxConnection.organization_id == organization_id,
            SandboxConnection.is_default.is_(True),
        )
        .values(is_default=False)
    )
    if except_id is not None:
        statement = statement.where(SandboxConnection.id != except_id)
    await db.execute(statement)


async def delete(db: AsyncSession, *, connection: SandboxConnection) -> None:
    await db.delete(connection)
    await db.flush()


async def names_for_ids(
    db: AsyncSession, *, organization_id: UUID, ids: list[UUID]
) -> dict[UUID, str]:
    """Friendly sandbox names for a project reader, without addresses or vault ids."""
    if not ids:
        return {}
    rows = await db.execute(
        select(SandboxConnection.id, SandboxConnection.name).where(
            SandboxConnection.organization_id == organization_id, SandboxConnection.id.in_(ids)
        )
    )
    return {row.id: row.name for row in rows.all()}
