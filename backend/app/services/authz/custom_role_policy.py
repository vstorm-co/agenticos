"""Who may define, change or delete an organization's custom roles.

The same refusals `CustomRoleService` made: a signed-in person in their own
name, then `roles:manage` on the membership as it stands now, then a definition
that stays inside the catalog ceiling and strictly below the requester.
App-admin bypass does not apply.
"""

from app.core.permissions import NOT_IN_CUSTOM_ROLES, Perm, outranks, role_perms_of
from app.services.authz.types import (
    CustomRoleAssignTarget,
    CustomRoleDefinitionTarget,
    CustomRoleManageTarget,
    Decision,
    Principal,
    Reason,
)


def may_manage_custom_roles(principal: Principal, target: CustomRoleManageTarget) -> Decision:
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    if principal.user_id is None or principal.api_key_id is not None or target.impersonating:
        return Decision(Reason.SESSION_REQUIRED)
    held = target.held or {}
    if Perm.ROLES_MANAGE not in held:
        return Decision(Reason.MISSING_PERMISSION)
    return Decision(Reason.ALLOWED)


def may_define_custom_role(principal: Principal, target: CustomRoleDefinitionTarget) -> Decision:
    """Whether this definition stays inside the catalog and below the requester."""
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    requested = target.requested
    if requested is not None:
        if any(perm in NOT_IN_CUSTOM_ROLES for perm in requested):
            return Decision(Reason.NOT_IN_CUSTOM_ROLES)
        if not outranks(target.held, requested):
            return Decision(Reason.ROLE_CEILING)
    existing = target.existing
    if existing is not None and not outranks(target.held, existing):
        return Decision(Reason.ROLE_CEILING)
    return Decision(Reason.ALLOWED)


def may_assign_custom_role(principal: Principal, target: CustomRoleAssignTarget) -> Decision:
    """Whether this membership may hand out the offered role.

    Same answers as `may_assign`: a custom role takes `roles:manage`, and the
    offered permissions must stay strictly below the assigner's own.
    """
    if target.organization_id != principal.organization_id:
        return Decision(Reason.NOT_ADMITTED)
    held = role_perms_of(principal.active_member_role or "", principal.role_perms)
    if target.custom_role_id is not None and Perm.ROLES_MANAGE not in held:
        return Decision(Reason.MISSING_PERMISSION)
    if not outranks(held, target.perms):
        return Decision(Reason.ROLE_CEILING)
    return Decision(Reason.ALLOWED)
