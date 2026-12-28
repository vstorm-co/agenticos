"""Knowledge-base row and listing policy owned by the authorization engine."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext, Perm, Scope
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.repositories import member_repo
from app.services.access import COLLECTION, resolve_access, visible_resource_ids
from app.services.authz.principals import PrincipalService


def owns(ctx: AuthContext, kb: KnowledgeBase) -> bool:
    return ctx.user_id is not None and kb.owner_user_id == ctx.user_id


async def personal_owner_is_member(db: AsyncSession, kb: KnowledgeBase) -> bool:
    """Whether a personal base's owner is still an active member of its organization.

    A personal base made outside any organization has no organization's key to
    spend, so it answers True.
    """
    if kb.organization_id is None:
        return True
    if kb.owner_user_id is None:
        return False
    member = await member_repo.get_active(
        db, organization_id=kb.organization_id, user_id=kb.owner_user_id
    )
    return member is not None


async def allows_kb(db: AsyncSession, ctx: AuthContext, kb: KnowledgeBase, *, edit: bool) -> bool:
    """One row policy for collections:view / collections:edit."""
    if kb.scope == KBScope.APP.value:
        return PrincipalService.app_admin_bypass_for(ctx) if edit else True
    if kb.scope == KBScope.PERSONAL.value:
        if not owns(ctx, kb):
            return False
        if not PrincipalService.key_allows(
            ctx, Perm.COLLECTIONS_EDIT if edit else Perm.COLLECTIONS_VIEW
        ):
            return False
        if edit:
            return await personal_owner_is_member(db, kb)
        return True
    return await resolve_access(
        db,
        ctx,
        kb,
        Perm.COLLECTIONS_EDIT if edit else Perm.COLLECTIONS_VIEW,
        resource_type=COLLECTION,
    )


async def listing_view_reach(db: AsyncSession, ctx: AuthContext) -> tuple[Scope, Sequence[UUID]]:
    """Effective role scope and explicit grants for the SQL form of collections:view."""
    shared = await visible_resource_ids(
        db, ctx, resource_type=COLLECTION, perm=Perm.COLLECTIONS_VIEW
    )
    return PrincipalService.scope_for(ctx, Perm.COLLECTIONS_VIEW), shared or []
