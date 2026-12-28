"""Member management routes (nested under /orgs/{org_id}/members)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import (
    CurrentUser,
    MemberSvc,
    PathOrgAuth,
    RecentSignIn,
    get_path_org_context,
    require_in_path_org,
)
from app.api.public_api import INTERNAL, PUBLIC
from app.core.exceptions import AuthorizationError
from app.core.permissions import Perm
from app.schemas.organization import (
    OrganizationMemberList,
    OrganizationMemberRead,
    OrganizationMemberUpdate,
    TransferOwnershipRequest,
)
from app.services.authz import PrincipalService
from app.services.impersonation import current_impersonation

router = APIRouter(dependencies=[PUBLIC])


@router.get(
    "/{org_id}/members",
    response_model=OrganizationMemberList,
    dependencies=[Depends(require_in_path_org(Perm.MEMBERS_VIEW))],
)
async def list_members(
    org_id: UUID,
    service: MemberSvc,
    ctx: PathOrgAuth,
    skip: int = Query(0, ge=0, description="Items to skip"),
    limit: int = Query(50, ge=1, le=100, description="Max items to return"),
) -> Any:
    """List members of an organization. Requires `members:view`.

    `last_action_at` is filled only for a caller holding `audit:read`, and is
    null for everyone else.
    """
    rows, total = await service.list_for_org(
        ctx,
        skip=skip,
        limit=limit,
        include_mfa=ctx.key_scopes is None and PrincipalService.holds(ctx, Perm.ORG_SETTINGS),
        include_activity=PrincipalService.holds(ctx, Perm.AUDIT_READ),
    )
    items = [
        OrganizationMemberRead(
            id=m.id,
            organization_id=m.organization_id,
            user_id=m.user_id,
            role=m.role,
            is_app_admin=is_app_admin,
            custom_role_id=m.custom_role_id,
            custom_role_name=m.custom_role.name if m.custom_role else None,
            email=email,
            full_name=full_name,
            avatar_url=avatar_url,
            avatar_color=avatar_color,
            joined_at=m.joined_at,
            source=m.source,
            can_change_role=can_change_role,
            totp_enabled=totp_enabled,
            oidc_mfa_verified_at=oidc_mfa_verified_at,
            last_action_at=last_action_at,
            onboarding_completed_at=completed_at,
            onboarding_current_step=None if completed_at else m.onboarding_current_step,
            onboarding_updated_at=m.onboarding_updated_at,
        )
        for (
            m,
            email,
            full_name,
            avatar_url,
            avatar_color,
            is_app_admin,
            completed_at,
            last_action_at,
            can_change_role,
            totp_enabled,
            oidc_mfa_verified_at,
        ) in rows
    ]
    return OrganizationMemberList(items=items, total=total)


@router.patch(
    "/{org_id}/members/{target_user_id}",
    response_model=OrganizationMemberRead,
    # `roles:manage`, the permission the service checks on the person: a key
    # narrowed to `members:manage` must not reach role changes through its
    # issuer's whole role.
    dependencies=[Depends(require_in_path_org(Perm.ROLES_MANAGE))],
)
async def update_member_role(
    org_id: UUID,
    target_user_id: UUID,
    data: OrganizationMemberUpdate,
    service: MemberSvc,
    ctx: PathOrgAuth,
) -> Any:
    """Change a member's role. Requires Owner or Admin."""
    (
        member,
        email,
        full_name,
        avatar_url,
        avatar_color,
        is_app_admin,
        completed_at,
    ) = await service.change_role(
        org_id, target_user_id, data.role, ctx, custom_role_id=data.custom_role_id
    )
    return OrganizationMemberRead(
        id=member.id,
        organization_id=member.organization_id,
        user_id=member.user_id,
        role=member.role,
        is_app_admin=is_app_admin,
        custom_role_id=member.custom_role_id,
        custom_role_name=member.custom_role.name if member.custom_role else None,
        email=email,
        full_name=full_name,
        avatar_url=avatar_url,
        avatar_color=avatar_color,
        joined_at=member.joined_at,
        source=member.source,
        onboarding_completed_at=completed_at,
        onboarding_current_step=None if completed_at else member.onboarding_current_step,
        onboarding_updated_at=member.onboarding_updated_at,
    )


@router.delete(
    "/{org_id}/members/{target_user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    dependencies=[Depends(require_in_path_org(Perm.MEMBERS_MANAGE))],
)
async def remove_member(
    org_id: UUID,
    target_user_id: UUID,
    service: MemberSvc,
    ctx: PathOrgAuth,
) -> None:
    """Remove a member from the organization. Requires Owner or Admin."""
    await service.remove(org_id, target_user_id, ctx)


# A person leaving, or handing over ownership, is a decision about themselves and
# not something to delegate to a script: these stay session-only (#2057).
@router.post(
    "/{org_id}/leave",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    openapi_extra=INTERNAL,
    dependencies=[Depends(get_path_org_context)],
)
async def leave_organization(
    org_id: UUID,
    service: MemberSvc,
    user: CurrentUser,
) -> None:
    """Leave an organization. Owner must transfer ownership first if others remain.

    An administrator impersonating the person cannot leave for them.
    """
    if current_impersonation() is not None:
        raise AuthorizationError(
            message="Only the person themselves can do this, not while impersonating them"
        )
    await service.leave(org_id, requester_id=user.id)


@router.post(
    "/{org_id}/transfer-ownership",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    openapi_extra=INTERNAL,
    dependencies=[RecentSignIn, Depends(get_path_org_context)],
)
async def transfer_ownership(
    org_id: UUID,
    data: TransferOwnershipRequest,
    service: MemberSvc,
    ctx: PathOrgAuth,
) -> None:
    """Transfer Owner role to another member. Caller becomes Admin.

    Needs a recent sign-in, or the password typed again (`POST /auth/step-up`).
    """
    await service.transfer_ownership(org_id, data.new_owner_user_id, ctx)
