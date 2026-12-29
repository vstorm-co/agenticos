"""Shared audiences for the memory library, private recall and Inbox delivery."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.memory_keys import group_owner_key, organization_owner_key
from app.services.authz.types import Principal
from app.core.permissions import Perm, Scope
from app.repositories import group_repo
from app.services.authz import PrincipalService


def can_read_shared_memory(ctx: Principal) -> bool:
    """Personal memory is independent of permission to read shared context."""
    return PrincipalService.scope_for(ctx, Perm.CONTEXT_VIEW) >= Scope.SHARED


async def shared_memory_keys(
    db: AsyncSession, ctx: Principal, *, include_groups: bool = True
) -> list[str]:
    """A group share reaches only current members, even with organization-wide access."""
    if not can_read_shared_memory(ctx):
        return []
    keys = [organization_owner_key(ctx.organization_id)]
    if include_groups:
        memberships = await group_repo.list_memberships_in_org(
            db, organization_id=ctx.organization_id, user_id=ctx.subject_id
        )
        keys.extend(group_owner_key(row.group_id) for row in memberships)
    return keys
