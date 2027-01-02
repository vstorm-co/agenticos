"""Shared row policy for the engine, organization KBs and legacy callers."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm
from app.db.models.resource_grant import GRANT_ORDER, GrantLevel
from app.db.models.skill import Skill
from app.repositories import resource_grant_repo
from app.services.access import (
    _PERM_MIN_GRANT,
    AGENT,
    SKILL,
    TABLE,
    OwnedResource,
    ResourceType,
    _scope_allows,
    platform_skill_write_allowed,
)
from app.services.authz.policies import current_scope, key_allows
from app.services.authz.types import Principal


def agent_allows(
    principal: Principal, resource: OwnedResource, perm: Perm, resource_type: ResourceType
) -> bool:
    """An agent has only its published grants, never a member role."""
    if (
        principal.principal_agent_id is None
        or resource.organization_id != principal.organization_id
    ):
        return False
    required = _PERM_MIN_GRANT.get(perm)
    if required is None:
        return False
    return any(
        kind == resource_type.key
        and resource_id == resource.id
        and GRANT_ORDER[GrantLevel(level)] >= GRANT_ORDER[required]
        for kind, resource_id, level in principal.agent_grants
    )


async def allows_shareable(
    db: AsyncSession,
    principal: Principal,
    resource: OwnedResource,
    perm: Perm,
    *,
    resource_type: ResourceType,
) -> bool:
    """Apply resource rules after admission, without re-entering authorize."""
    subject = principal.user_id
    if subject is None:
        return agent_allows(principal, resource, perm, resource_type)
    if resource.organization_id != principal.organization_id:
        return False

    if (
        resource_type is SKILL
        and perm is Perm.SKILLS_EDIT
        and isinstance(resource, Skill)
        and not platform_skill_write_allowed(principal, resource.name)
    ):
        return False

    if resource_type is TABLE:
        from app.services.task_access import table_access

        managed = await table_access(db, principal, resource.id, perm)
        if managed is not None:
            return managed

    if _scope_allows(current_scope(principal, perm), resource, subject):
        return True

    required = _PERM_MIN_GRANT.get(perm)
    if required is None or not key_allows(principal.key_scopes, perm):
        return False

    granted = await resource_grant_repo.get_level(
        db,
        organization_id=principal.organization_id,
        subject_user_id=subject,
        resource_type=resource_type.key,
        resource_id=resource.id,
        **(
            {"excluded_levels": frozenset({GrantLevel.READ})}
            if resource_type is AGENT and perm is Perm.AGENTS_RUN
            else {}
        ),
    )
    if granted is None or (perm is Perm.AGENTS_RUN and granted is GrantLevel.READ):
        return False
    return GRANT_ORDER[granted] >= GRANT_ORDER[required]
