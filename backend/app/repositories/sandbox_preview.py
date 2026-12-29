"""Data access for sandbox previews."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.sandbox_preview import SandboxPreview, SandboxPreviewState


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    conversation_id: UUID,
    agent_workspace_id: UUID,
    created_by_id: UUID | None,
    remote_id: str,
    port: int,
    path: str,
    title: str,
    state: SandboxPreviewState,
    reason: str | None,
    expires_at: datetime,
) -> SandboxPreview:
    row = SandboxPreview(
        organization_id=organization_id,
        conversation_id=conversation_id,
        agent_workspace_id=agent_workspace_id,
        created_by_id=created_by_id,
        remote_id=remote_id,
        port=port,
        path=path,
        title=title,
        state=state,
        reason=reason,
        expires_at=expires_at,
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def get(
    db: AsyncSession,
    preview_id: UUID,
    *,
    organization_id: UUID,
    conversation_id: UUID | None = None,
) -> SandboxPreview | None:
    query = select(SandboxPreview).where(
        SandboxPreview.id == preview_id, SandboxPreview.organization_id == organization_id
    )
    if conversation_id is not None:
        query = query.where(SandboxPreview.conversation_id == conversation_id)
    return (await db.execute(query)).scalar_one_or_none()


async def open_for_workspace(
    db: AsyncSession, agent_workspace_id: UUID
) -> Sequence[SandboxPreview]:
    """The workspace's preview that is not closed, as a list for the caller to close."""
    result = await db.execute(
        select(SandboxPreview).where(
            SandboxPreview.agent_workspace_id == agent_workspace_id,
            SandboxPreview.closed_at.is_(None),
        )
    )
    return result.scalars().all()


async def list_for_conversation(
    db: AsyncSession, *, organization_id: UUID, conversation_id: UUID, limit: int
) -> Sequence[SandboxPreview]:
    result = await db.execute(
        select(SandboxPreview)
        .where(
            SandboxPreview.organization_id == organization_id,
            SandboxPreview.conversation_id == conversation_id,
        )
        .order_by(SandboxPreview.created_at.desc(), SandboxPreview.id.desc())
        .limit(limit)
    )
    return result.scalars().all()


async def set_state(
    db: AsyncSession,
    row: SandboxPreview,
    *,
    state: SandboxPreviewState,
    reason: str | None,
    closed_at: datetime | None = None,
) -> SandboxPreview:
    row.state = state
    row.reason = reason
    if closed_at is not None:
        row.closed_at = closed_at
    await db.flush()
    await db.refresh(row)
    return row
