"""Membership mutation policy: ceilings roles and grants alone express."""

from app.core.permissions import OrgRoleName
from app.services.authz.membership_policy import (
    may_assign_role,
    may_invite,
    may_leave,
    may_manage_members,
    may_manage_roles,
    may_remove_member,
    may_transfer_ownership,
)


def test_admin_may_manage_but_not_transfer() -> None:
    assert may_manage_roles(requester_role=OrgRoleName.ADMIN.value)
    assert may_manage_members(requester_role=OrgRoleName.ADMIN.value)
    assert not may_transfer_ownership(requester_role=OrgRoleName.ADMIN.value)


def test_admin_cannot_touch_peer_admin() -> None:
    assert not may_assign_role(
        requester_role=OrgRoleName.ADMIN.value,
        target_role=OrgRoleName.ADMIN.value,
        new_role=OrgRoleName.MEMBER.value,
    )
    assert not may_remove_member(
        requester_role=OrgRoleName.ADMIN.value,
        target_role=OrgRoleName.ADMIN.value,
        owner_count=2,
    )


def test_a_role_change_cannot_demote_an_owner() -> None:
    assert not may_assign_role(
        requester_role=OrgRoleName.OWNER.value,
        target_role=OrgRoleName.OWNER.value,
        new_role=OrgRoleName.MEMBER.value,
    )


def test_owner_leave_needs_transfer_when_others_remain() -> None:
    assert not may_leave(role=OrgRoleName.OWNER.value, member_count=2)
    assert may_leave(role=OrgRoleName.OWNER.value, member_count=1)


def test_invite_ceiling() -> None:
    assert may_invite(requester_role=OrgRoleName.ADMIN.value, offered_role=OrgRoleName.MEMBER.value)
    assert not may_invite(
        requester_role=OrgRoleName.ADMIN.value, offered_role=OrgRoleName.OWNER.value
    )
    assert not may_invite(
        requester_role=OrgRoleName.VIEWER.value, offered_role=OrgRoleName.MEMBER.value
    )
