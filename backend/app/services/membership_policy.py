"""Membership mutation rules owned by the authorization engine.

Invite, role change, remove, leave and transfer share one ceiling:
`assignable_roles(requester_role)`. Callers pass the requester's stored
membership role (today) — app-admin bypass is not applied here, matching
historical MemberService behaviour.
"""

from app.core.permissions import (
    CUSTOM_ROLE,
    Perm,
    RoleGrants,
    assignable_roles,
    outranks,
    role_has,
    role_perms_of,
)
from app.db.models.organization import OrgRole


def may_manage_roles(*, requester_role: str | None) -> bool:
    return requester_role is not None and role_has(requester_role, Perm.ROLES_MANAGE)


def may_manage_members(*, requester_role: str | None) -> bool:
    return requester_role is not None and role_has(requester_role, Perm.MEMBERS_MANAGE)


def may_transfer_ownership(*, requester_role: str | None) -> bool:
    return requester_role is not None and role_has(requester_role, Perm.ORG_DELETE)


def outranks_role(requester_role: str, role: str, grants: RoleGrants | None = None) -> bool:
    """Bound a stored custom role by its grants. An unresolved role is never assignable."""
    if role == CUSTOM_ROLE:
        return (
            grants is not None
            and role_has(requester_role, Perm.ROLES_MANAGE)
            and outranks(role_perms_of(requester_role), dict(grants))
        )
    return role in assignable_roles(requester_role)


def may_assign_role(
    *,
    requester_role: str,
    target_role: str,
    new_role: str,
    target_perms: RoleGrants | None = None,
    offered_perms: RoleGrants | None = None,
) -> bool:
    """Whether `requester_role` may change `target_role` to `new_role`."""
    if target_role == OrgRole.OWNER.value:
        return False
    return outranks_role(requester_role, target_role, target_perms) and outranks_role(
        requester_role, new_role, offered_perms
    )


def may_remove_member(
    *,
    requester_role: str,
    target_role: str,
    target_perms: RoleGrants | None = None,
    owner_count: int,
) -> bool:
    """Whether `requester_role` may remove a member holding `target_role`."""
    if target_role == OrgRole.OWNER.value:
        if owner_count <= 1:
            return False
        return requester_role == OrgRole.OWNER.value
    return outranks_role(requester_role, target_role, target_perms)


def may_leave(*, role: str, member_count: int) -> bool:
    """Whether a member with `role` may leave when the org has `member_count` people."""
    return not (role == OrgRole.OWNER.value and member_count > 1)


def may_invite(
    *, requester_role: str | None, offered_role: str, offered_perms: RoleGrants | None = None
) -> bool:
    if not may_manage_members(requester_role=requester_role):
        return False
    assert requester_role is not None
    return outranks_role(requester_role, offered_role, offered_perms)


def assignable_for(requester_role: str) -> frozenset[str]:
    return frozenset(assignable_roles(requester_role))
