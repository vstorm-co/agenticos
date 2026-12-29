"""Knowledge-base row policy owned by the authorization engine."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.repositories import member_repo
from app.services.access import COLLECTION
from app.services.authz.policies import app_admin_bypass, key_allows
from app.services.authz.shareable import allows_shareable
from app.services.authz.types import Principal


def owns(principal: Principal, kb: KnowledgeBase) -> bool:
    return principal.user_id is not None and kb.owner_user_id == principal.user_id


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


async def allows_kb(
    db: AsyncSession, principal: Principal, kb: KnowledgeBase, *, edit: bool
) -> bool:
    """One row policy for collections:view / collections:edit."""
    if kb.scope == KBScope.APP.value:
        return app_admin_bypass(principal) if edit else True
    if kb.scope == KBScope.PERSONAL.value:
        if not owns(principal, kb):
            return False
        if not key_allows(
            principal.key_scopes, Perm.COLLECTIONS_EDIT if edit else Perm.COLLECTIONS_VIEW
        ):
            return False
        if edit:
            return await personal_owner_is_member(db, kb)
        return True
    return await allows_shareable(
        db,
        principal,
        kb,
        Perm.COLLECTIONS_EDIT if edit else Perm.COLLECTIONS_VIEW,
        resource_type=COLLECTION,
    )
