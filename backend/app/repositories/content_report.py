"""Content report and member block repository (PostgreSQL async).

Every read and write names the organization: a report or a block from another
organization is never found.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent
from app.db.models.content_report import ContentReport, MemberBlock, ReportStatus
from app.db.models.user import User


async def create_report(
    db: AsyncSession,
    *,
    organization_id: UUID,
    reporter_user_id: UUID,
    message_id: UUID,
    conversation_id: UUID,
    reported_user_id: UUID | None,
    agent_id: UUID | None,
    message_role: str,
    excerpt: str,
    reason: str,
    note: str | None,
    blocked_author: bool,
) -> ContentReport:
    report = ContentReport(
        organization_id=organization_id,
        reporter_user_id=reporter_user_id,
        message_id=message_id,
        conversation_id=conversation_id,
        reported_user_id=reported_user_id,
        agent_id=agent_id,
        message_role=message_role,
        excerpt=excerpt,
        reason=reason,
        note=note,
        blocked_author=blocked_author,
    )
    db.add(report)
    await db.flush()
    await db.refresh(report)
    return report


async def lock_report(
    db: AsyncSession, report_id: UUID, *, organization_id: UUID
) -> ContentReport | None:
    """The report locked until the transaction ends, so two moderators settle it once."""
    result = await db.execute(
        select(ContentReport)
        .where(ContentReport.id == report_id, ContentReport.organization_id == organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def list_reports(
    db: AsyncSession, *, organization_id: UUID, status: ReportStatus, skip: int, limit: int
) -> tuple[list[ContentReport], int]:
    """One page of the organization's reports in a status, the newest first."""
    where = (ContentReport.organization_id == organization_id, ContentReport.status == status)
    total = await db.scalar(select(func.count()).select_from(ContentReport).where(*where))
    result = await db.execute(
        select(ContentReport)
        .where(*where)
        .order_by(ContentReport.created_at.desc(), ContentReport.id)
        .offset(skip)
        .limit(limit)
    )
    return list(result.scalars().all()), total or 0


async def settle_open_for_message(
    db: AsyncSession,
    *,
    organization_id: UUID,
    message_id: UUID,
    status: ReportStatus,
    resolved_by_user_id: UUID,
) -> None:
    """Settle every open report of one message."""
    await db.execute(
        sql_update(ContentReport)
        .where(
            ContentReport.organization_id == organization_id,
            ContentReport.message_id == message_id,
            ContentReport.status == ReportStatus.OPEN,
        )
        .values(
            status=status,
            resolved_by_user_id=resolved_by_user_id,
            resolved_at=datetime.now(UTC),
        )
        .execution_options(synchronize_session=False)
    )


async def settle(
    db: AsyncSession, report: ContentReport, *, status: ReportStatus, resolved_by_user_id: UUID
) -> ContentReport:
    report.status = status
    report.resolved_by_user_id = resolved_by_user_id
    report.resolved_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(report)
    return report


async def users(db: AsyncSession, user_ids: set[UUID]) -> dict[UUID, User]:
    """The users with these ids, by id."""
    if not user_ids:
        return {}
    result = await db.execute(select(User).where(User.id.in_(user_ids)))
    return {user.id: user for user in result.scalars().all()}


async def agents(db: AsyncSession, agent_ids: set[UUID]) -> dict[UUID, Agent]:
    """The agents with these ids, by id."""
    if not agent_ids:
        return {}
    result = await db.execute(select(Agent).where(Agent.id.in_(agent_ids)))
    return {agent.id: agent for agent in result.scalars().all()}


async def block(
    db: AsyncSession, *, organization_id: UUID, blocker_user_id: UUID, blocked_user_id: UUID
) -> None:
    """Block a member; blocking one already blocked changes nothing."""
    await db.execute(
        insert(MemberBlock)
        .values(
            organization_id=organization_id,
            blocker_user_id=blocker_user_id,
            blocked_user_id=blocked_user_id,
        )
        .on_conflict_do_nothing(constraint="uq_member_block")
    )


async def unblock(
    db: AsyncSession, *, organization_id: UUID, blocker_user_id: UUID, blocked_user_id: UUID
) -> bool:
    """Whether there was a block to lift."""
    result = await db.execute(
        delete(MemberBlock)
        .where(
            MemberBlock.organization_id == organization_id,
            MemberBlock.blocker_user_id == blocker_user_id,
            MemberBlock.blocked_user_id == blocked_user_id,
        )
        .returning(MemberBlock.id)
    )
    return result.scalar_one_or_none() is not None


async def blockers_among(
    db: AsyncSession, *, organization_id: UUID, blocked_user_id: UUID, user_ids: list[UUID]
) -> set[UUID]:
    """Who of these people blocked somebody."""
    return set(
        await db.scalars(
            select(MemberBlock.blocker_user_id).where(
                MemberBlock.organization_id == organization_id,
                MemberBlock.blocked_user_id == blocked_user_id,
                MemberBlock.blocker_user_id.in_(user_ids),
            )
        )
    )


async def list_blocks(
    db: AsyncSession, *, organization_id: UUID, blocker_user_id: UUID
) -> list[MemberBlock]:
    result = await db.execute(
        select(MemberBlock)
        .where(
            MemberBlock.organization_id == organization_id,
            MemberBlock.blocker_user_id == blocker_user_id,
        )
        .order_by(MemberBlock.created_at.desc(), MemberBlock.id)
    )
    return list(result.scalars().all())
