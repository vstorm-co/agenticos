"""Data access for private browser profile bindings and retryable cleanup receipts."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.models.browser_profile import BrowserProfile


def _orphaned() -> ColumnElement[bool]:
    return or_(
        BrowserProfile.invalidated,
        BrowserProfile.organization_id.is_(None),
        BrowserProfile.user_id.is_(None),
        BrowserProfile.connection_id.is_(None),
        BrowserProfile.agent_id.is_(None),
        and_(BrowserProfile.scope == "conversation", BrowserProfile.conversation_id.is_(None)),
    )


async def active(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, connection_id: UUID, logical_key: str
) -> BrowserProfile | None:
    result = await db.execute(
        select(BrowserProfile)
        .where(
            BrowserProfile.organization_id == organization_id,
            BrowserProfile.user_id == user_id,
            BrowserProfile.connection_id == connection_id,
            BrowserProfile.logical_key == logical_key,
            ~_orphaned(),
        )
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def get(
    db: AsyncSession, profile_id: UUID, *, organization_id: UUID, user_id: UUID
) -> BrowserProfile | None:
    result = await db.execute(
        select(BrowserProfile).where(
            BrowserProfile.id == profile_id,
            BrowserProfile.organization_id == organization_id,
            BrowserProfile.user_id == user_id,
            ~_orphaned(),
        )
    )
    return result.scalar_one_or_none()


async def add(db: AsyncSession, row: BrowserProfile) -> None:
    db.add(row)
    await db.flush()
    await db.refresh(row)


async def invalidate_person(db: AsyncSession, *, organization_id: UUID, user_id: UUID) -> None:
    await db.execute(
        update(BrowserProfile)
        .where(
            BrowserProfile.organization_id == organization_id,
            BrowserProfile.user_id == user_id,
        )
        .values(invalidated=True)
    )
    await db.flush()


async def cleanup_candidates(db: AsyncSession, *, limit: int = 20) -> Sequence[BrowserProfile]:
    result = await db.execute(
        select(BrowserProfile)
        .where(_orphaned())
        .order_by(
            func.coalesce(BrowserProfile.updated_at, BrowserProfile.created_at),
            BrowserProfile.id,
        )
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return result.scalars().all()


async def delete(db: AsyncSession, row: BrowserProfile) -> None:
    await db.delete(row)
    await db.flush()
