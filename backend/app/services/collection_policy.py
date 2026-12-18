"""Knowledge-base row and listing policy owned by the authorization engine."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext, Perm
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.repositories import member_repo
from app.services.access import COLLECTION
from app.services.authz.list_reach import Empty, SeeAll, collections_view_reach
from app.services.authz.principals import PrincipalService
from app.services.authz.shareable import allows_shareable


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
    return await allows_shareable(
        db,
        ctx,
        kb,
        Perm.COLLECTIONS_EDIT if edit else Perm.COLLECTIONS_VIEW,
        resource_type=COLLECTION,
    )


async def listing_view_reach(db: AsyncSession, ctx: AuthContext) -> tuple[bool, Sequence[UUID]]:
    """`see_all_org` and grant ids for the SQL form of collections:view."""
    if ctx.is_anonymous:
        return False, []
    principal = PrincipalService.context_facts(ctx)
    # F0: twin of AuthorizationService.collections_view_list_reach (no engine import: cycle).
    reach = await collections_view_reach(db, principal)
    if reach is SeeAll:
        return True, []
    if reach is Empty:
        return False, []
    return False, list(reach)
