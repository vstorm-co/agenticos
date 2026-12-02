"""What an agent's archive turned off: recorded at the archive, read and cleared after."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent_archive_stop import AgentArchiveStop


async def record(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID, items: Sequence[tuple[str, UUID]]
) -> None:
    """Remember each `(kind, item_id)` this archive turned off. One recorded already stays."""
    if not items:
        return
    statement = insert(AgentArchiveStop).values(
        [
            {
                "organization_id": organization_id,
                "agent_id": agent_id,
                "kind": kind,
                "item_id": item,
            }
            for kind, item in items
        ]
    )
    await db.execute(statement.on_conflict_do_nothing(constraint="uq_agent_archive_stop_item"))


async def list_for_agent(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID
) -> list[AgentArchiveStop]:
    result = await db.execute(
        select(AgentArchiveStop)
        .where(
            AgentArchiveStop.organization_id == organization_id,
            AgentArchiveStop.agent_id == agent_id,
        )
        .order_by(AgentArchiveStop.kind, AgentArchiveStop.stopped_at)
    )
    return list(result.scalars().all())


async def forget(db: AsyncSession, *, organization_id: UUID, ids: Sequence[UUID]) -> None:
    """Drop rows whose item is on again or gone."""
    if not ids:
        return
    await db.execute(
        delete(AgentArchiveStop).where(
            AgentArchiveStop.organization_id == organization_id, AgentArchiveStop.id.in_(list(ids))
        )
    )


async def forget_item(db: AsyncSession, *, organization_id: UUID, kind: str, item_id: UUID) -> None:
    """Drop the record of one item: somebody decided its state since the archive took it."""
    await db.execute(
        delete(AgentArchiveStop).where(
            AgentArchiveStop.organization_id == organization_id,
            AgentArchiveStop.kind == kind,
            AgentArchiveStop.item_id == item_id,
        )
    )
