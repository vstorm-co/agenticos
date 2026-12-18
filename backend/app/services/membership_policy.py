"""Membership mutation rules owned by the authorization engine.

Invite, role change, remove, leave and transfer share one ceiling:
`assignable_roles(requester_role)`. Callers pass the requester's stored
membership role (today) — app-admin bypass is not applied here, matching
historical MemberService behaviour.
"""

from app.core.permissions import Perm, assignable_roles, role_has
from app.db.models.organization import OrgRole


def may_manage_roles(*, requester_role: str | None) -> bool:
    return requester_role is not None and role_has(requester_role, Perm.ROLES_MANAGE)


def may_manage_members(*, requester_role: str | None) -> bool:
    return requester_role is not None and role_has(requester_role, Perm.MEMBERS_MANAGE)


def may_transfer_ownership(*, requester_role: str | None) -> bool:
    return requester_role is not None and role_has(requester_role, Perm.ORG_DELETE)


def may_assign_role(*, requester_role: str, target_role: str, new_role: str) -> bool:
    """Whether `requester_role` may change `target_role` to `new_role`."""
    if target_role == OrgRole.OWNER.value:
        return False
    ceiling = assignable_roles(requester_role)
    return target_role in ceiling and new_role in ceiling


def may_remove_member(
    *,
    requester_role: str,
    target_role: str,
    owner_count: int,
) -> bool:
    """Whether `requester_role` may remove a member holding `target_role`."""
    if target_role == OrgRole.OWNER.value:
        if owner_count <= 1:
            return False
        return requester_role == OrgRole.OWNER.value
    return target_role in assignable_roles(requester_role)


def may_leave(*, role: str, member_count: int) -> bool:
    """Whether a member with `role` may leave when the org has `member_count` people."""
    return not (role == OrgRole.OWNER.value and member_count > 1)


def may_invite(*, requester_role: str | None, offered_role: str) -> bool:
    if not may_manage_members(requester_role=requester_role):
        return False
    assert requester_role is not None
    return offered_role in assignable_roles(requester_role)


def assignable_for(requester_role: str) -> frozenset[str]:
    return frozenset(assignable_roles(requester_role))
