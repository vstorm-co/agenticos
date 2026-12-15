"""Membership invite / leave policy via AuthorizationService.decide (M5)."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.core.permissions import OrgRoleName
from app.db.models.organization import OrgRole
from app.services.authz import Action, AuthorizationService, MembershipTarget
from app.services.authz.types import Credential, Execution, Principal, Reason

pytestmark = pytest.mark.anyio

_ORG = uuid4()
_PERSON = uuid4()


def _principal(
    *,
    role: str | None = OrgRoleName.ADMIN.value,
    app_admin: bool = False,
) -> Principal:
    return Principal(
        subject_id=_PERSON,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _engine() -> AuthorizationService:
    return AuthorizationService(MagicMock())


async def test_admin_can_invite_member_role() -> None:
    decision = _engine().decide(
        _principal(role=OrgRoleName.ADMIN.value),
        Action.MEMBER_INVITE,
        MembershipTarget(organization_id=_ORG, offered_role=OrgRoleName.MEMBER.value),
    )
    assert decision.allowed


async def test_viewer_cannot_invite() -> None:
    decision = _engine().decide(
        _principal(role=OrgRoleName.VIEWER.value),
        Action.MEMBER_INVITE,
        MembershipTarget(organization_id=_ORG, offered_role=OrgRoleName.MEMBER.value),
    )
    assert not decision.allowed
    assert decision.reason is Reason.MISSING_PERMISSION


async def test_admin_cannot_invite_owner_role() -> None:
    decision = _engine().decide(
        _principal(role=OrgRoleName.ADMIN.value),
        Action.MEMBER_INVITE,
        MembershipTarget(organization_id=_ORG, offered_role=OrgRole.OWNER.value),
    )
    assert not decision.allowed
    assert decision.reason is Reason.ROLE_CEILING


async def test_owner_may_leave_when_last_member() -> None:
    decision = _engine().decide(
        _principal(role=OrgRoleName.OWNER.value),
        Action.MEMBER_LEAVE,
        MembershipTarget(organization_id=_ORG, member_count=1),
    )
    assert decision.allowed


async def test_owner_must_transfer_before_leave_when_others_remain() -> None:
    decision = _engine().decide(
        _principal(role=OrgRoleName.OWNER.value),
        Action.MEMBER_LEAVE,
        MembershipTarget(organization_id=_ORG, member_count=3),
    )
    assert not decision.allowed
    assert decision.reason is Reason.MUST_TRANSFER


async def test_owner_may_transfer() -> None:
    decision = _engine().decide(
        _principal(role=OrgRoleName.OWNER.value),
        Action.MEMBER_TRANSFER,
        MembershipTarget(organization_id=_ORG),
    )
    assert decision.allowed


async def test_app_admin_viewer_cannot_transfer() -> None:
    decision = _engine().decide(
        _principal(role=OrgRoleName.VIEWER.value, app_admin=True),
        Action.MEMBER_TRANSFER,
        MembershipTarget(organization_id=_ORG),
    )
    assert not decision.allowed
    assert decision.reason is Reason.MISSING_PERMISSION


async def test_non_member_app_admin_cannot_transfer() -> None:
    decision = _engine().decide(
        _principal(role=None, app_admin=True),
        Action.MEMBER_TRANSFER,
        MembershipTarget(organization_id=_ORG),
    )
    assert not decision.allowed
    assert decision.reason is Reason.MISSING_PERMISSION


async def test_app_admin_cannot_remove_an_owner() -> None:
    decision = _engine().decide(
        _principal(role=OrgRoleName.ADMIN.value, app_admin=True),
        Action.MEMBER_REMOVE,
        MembershipTarget(
            organization_id=_ORG,
            target_role=OrgRole.OWNER.value,
            owner_count=2,
        ),
    )
    assert not decision.allowed
    assert decision.reason is Reason.TARGET_IS_OWNER


async def test_owner_who_is_app_admin_may_remove_a_co_owner() -> None:
    decision = _engine().decide(
        _principal(role=OrgRoleName.OWNER.value, app_admin=True),
        Action.MEMBER_REMOVE,
        MembershipTarget(
            organization_id=_ORG,
            target_role=OrgRole.OWNER.value,
            owner_count=2,
        ),
    )
    assert decision.allowed
