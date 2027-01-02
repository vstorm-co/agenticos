"""Shared audiences for the memory library, private recall and Inbox delivery."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.memory_keys import group_owner_key, organization_owner_key
from app.repositories import group_repo
from app.services.authz.types import Principal


def can_read_shared_memory(ctx: Principal) -> bool:
    """Personal memory is independent of permission to read shared context."""
    from app.services.authz import Action, AuthorizationService, MemoryTarget

    return (
        AuthorizationService()
        .decide(
            ctx,
            Action.MEMORY_READ_SHARED,
            MemoryTarget(organization_id=ctx.organization_id, library="organization"),
        )
        .allowed
    )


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
