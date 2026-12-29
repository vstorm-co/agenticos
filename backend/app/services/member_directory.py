"""Member details for display on resources outside the directory."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.authz.types import Principal
from app.core.permissions import Perm
from app.repositories import member_repo
from app.services.authz import PrincipalService


async def visible_member_emails(
    db: AsyncSession, ctx: Principal, *, user_ids: list[UUID]
) -> dict[UUID, str | None]:
    """Resolve addresses within the caller's organization and credential scope."""
    if not PrincipalService.holds(ctx, Perm.MEMBERS_VIEW):
        return {}
    return await member_repo.get_emails_for_users(
        db, organization_id=ctx.organization_id, user_ids=user_ids
    )
