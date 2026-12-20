"""The manual statuses people set: Focus and Away (#3902)."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.user_status import UserStatus


async def upsert(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    state: str,
    until: datetime,
    text: str | None,
) -> UserStatus | None:
    """Return the written status, or None when the existing row already matches.

    `INSERT ... ON CONFLICT DO UPDATE`, so two first writes racing each other
    update one row rather than one of them failing on the primary key.
    """
    result = await db.execute(
        insert(UserStatus)
        .values(
            organization_id=organization_id, user_id=user_id, state=state, until=until, text=text
        )
        .on_conflict_do_update(
            index_elements=[UserStatus.organization_id, UserStatus.user_id],
            set_={"state": state, "until": until, "text": text, "updated_at": func.now()},
            where=or_(
                UserStatus.state.is_distinct_from(state),
                UserStatus.until.is_distinct_from(until),
                UserStatus.text.is_distinct_from(text),
            ),
        )
        .returning(UserStatus)
        .execution_options(populate_existing=True)
    )
    status = result.scalar_one_or_none()
    await db.flush()
    return status


async def delete(db: AsyncSession, *, organization_id: UUID, user_id: UUID) -> bool:
    """Clear the person's status in the organization. Whether there was one."""
    result = await db.execute(
        sql_delete(UserStatus)
        .where(UserStatus.organization_id == organization_id, UserStatus.user_id == user_id)
        .returning(UserStatus.user_id)
    )
    await db.flush()
    return result.scalar_one_or_none() is not None


async def list_current(
    db: AsyncSession, *, organization_id: UUID, user_ids: Sequence[UUID], now: datetime
) -> list[UserStatus]:
    """The statuses of these people in the organization that have not ended by `now`."""
    result = await db.execute(
        select(UserStatus).where(
            UserStatus.organization_id == organization_id,
            UserStatus.user_id.in_(user_ids),
            UserStatus.until > now,
        )
    )
    return list(result.scalars().all())
