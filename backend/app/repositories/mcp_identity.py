"""Deployment key storage and dispatch audit lookup for MCP member identity."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.mcp_identity_key import McpIdentityKey

DISPATCH_ACTION = "mcp_connection.identity_sent"


async def lock(db: AsyncSession, resource: str) -> None:
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(resource, 0))))


async def latest(db: AsyncSession, *, as_of: datetime | None = None) -> McpIdentityKey | None:
    stmt = select(McpIdentityKey).order_by(McpIdentityKey.active_from.desc()).limit(1)
    if as_of is not None:
        stmt = stmt.where(McpIdentityKey.active_from <= as_of)
    return await db.scalar(stmt)


async def published(db: AsyncSession, now: datetime) -> list[dict[str, str]]:
    result = await db.scalars(
        select(McpIdentityKey.public_jwk)
        .where((McpIdentityKey.publish_until.is_(None)) | (McpIdentityKey.publish_until > now))
        .order_by(McpIdentityKey.active_from)
    )
    return list(result)


async def add(db: AsyncSession, key: McpIdentityKey) -> None:
    db.add(key)
    await db.flush()


async def retire(db: AsyncSession, key: McpIdentityKey, publish_until: datetime) -> None:
    key.publish_until = publish_until
    await db.flush()


async def prune(db: AsyncSession, now: datetime) -> None:
    await db.execute(delete(McpIdentityKey).where(McpIdentityKey.publish_until <= now))


async def dispatched(
    db: AsyncSession, *, organization_id: UUID, run_id: UUID, connection_id: UUID
) -> bool:
    return (
        await db.scalar(
            select(AppAdminAuditLog.id)
            .where(
                AppAdminAuditLog.organization_id == organization_id,
                AppAdminAuditLog.action == DISPATCH_ACTION,
                AppAdminAuditLog.target_id == str(connection_id),
                AppAdminAuditLog.details["run"].astext == str(run_id),
                AppAdminAuditLog.details["surface"].astext != "page",
            )
            .limit(1)
        )
        is not None
    )
