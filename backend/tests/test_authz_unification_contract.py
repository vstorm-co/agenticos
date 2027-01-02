"""Named leftover Actions keep today's allow and deny."""

from uuid import uuid4

import pytest

from app.core.permissions import OrgRoleName, Perm, Scope
from app.services.authz import (
    Action,
    ArtifactOwnerTarget,
    AuthorizationService,
    DeploymentAdminTarget,
    EvalTarget,
    InvitationTarget,
    MemoryTarget,
    OrganizationTarget,
    TelephonyTarget,
)
from app.services.authz.types import Credential, Execution, Principal, Reason

pytestmark = pytest.mark.security

_ORG = uuid4()
_USER = uuid4()
_OTHER = uuid4()


def _principal(
    *,
    role: str | None = OrgRoleName.MEMBER.value,
    user_id=_USER,
    app_admin: bool = False,
    api_key_id=None,
    key_scopes=None,
    key_internal: bool = False,
) -> Principal:
    return Principal(
        user_id=user_id,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=Execution.REQUEST,
        credential=Credential.API_KEY if api_key_id is not None else Credential.SESSION,
        impersonator_id=None,
        key_scopes=key_scopes,
        deployment_admin_granted=False,
        api_key_id=api_key_id,
        key_internal=key_internal,
    )


def test_shared_memory_read_follows_context_view_scope() -> None:
    engine = AuthorizationService()
    target = MemoryTarget(organization_id=_ORG, library="organization")
    own_only = Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role="custom",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        role_perms=((Perm.CONTEXT_VIEW, Scope.OWN),),
    )
    member = engine.decide(_principal(), Action.MEMORY_READ_SHARED, target)
    assert engine.decide(own_only, Action.MEMORY_READ_SHARED, target).allowed is False
    assert member.allowed is True


def test_memory_erase_refuses_a_run_credential() -> None:
    decision = AuthorizationService().decide(
        _principal(role=OrgRoleName.OWNER.value, key_internal=True, api_key_id=uuid4()),
        Action.MEMORY_ERASE,
        MemoryTarget(organization_id=_ORG, subject_user_id=_USER),
    )
    assert decision.allowed is False


def test_artifact_owner_change_needs_the_owner_as_themselves() -> None:
    engine = AuthorizationService()
    target = ArtifactOwnerTarget(
        organization_id=_ORG, owner_user_id=_USER, artifacts_edit_scope=Scope.OWN
    )
    assert engine.decide(_principal(), Action.ARTIFACT_CHANGE_OWNER, target).allowed
    keyed = engine.decide(_principal(api_key_id=uuid4()), Action.ARTIFACT_CHANGE_OWNER, target)
    assert keyed.reason is Reason.NOT_IN_PERSON


def test_invitation_revoke_allows_the_invitee() -> None:
    decision = AuthorizationService().decide(
        _principal(),
        Action.INVITATIONS_REVOKE,
        InvitationTarget(
            organization_id=_ORG,
            invitee_email="pat@example.com",
            requester_email="Pat@example.com",
        ),
    )
    assert decision.allowed


def test_telephony_read_is_own_call_or_channels_manage() -> None:
    engine = AuthorizationService()
    own = engine.decide(
        _principal(),
        Action.TELEPHONY_READ,
        TelephonyTarget(organization_id=_ORG, owner_user_id=_USER),
    )
    other = engine.decide(
        _principal(),
        Action.TELEPHONY_READ,
        TelephonyTarget(organization_id=_ORG, owner_user_id=_OTHER),
    )
    admin = engine.decide(
        _principal(role=OrgRoleName.ADMIN.value),
        Action.TELEPHONY_READ,
        TelephonyTarget(organization_id=_ORG, owner_user_id=_OTHER),
    )
    assert own.allowed
    assert other.allowed is False
    assert admin.allowed


def test_evals_view_needs_runs_view() -> None:
    engine = AuthorizationService()
    target = EvalTarget(organization_id=_ORG)
    assert engine.decide(_principal(), Action.EVALS_VIEW, target).allowed is False
    assert engine.decide(
        _principal(role=OrgRoleName.BUILDER.value), Action.EVALS_VIEW, target
    ).allowed


def test_deployment_admin_is_the_account_flag() -> None:
    engine = AuthorizationService()
    principal = _principal()
    assert engine.decide(
        principal,
        Action.DEPLOYMENT_ADMIN,
        DeploymentAdminTarget(account_is_app_admin=True),
    ).allowed
    assert (
        engine.decide(
            principal,
            Action.DEPLOYMENT_ADMIN,
            DeploymentAdminTarget(account_is_app_admin=False),
        ).reason
        is Reason.DEPLOYMENT_ADMIN
    )


def test_channels_and_budgets_are_org_actions() -> None:
    engine = AuthorizationService()
    target = OrganizationTarget(organization_id=_ORG)
    member = _principal()
    admin = _principal(role=OrgRoleName.ADMIN.value)
    assert engine.decide(member, Action.CHANNELS_MANAGE, target).allowed is False
    assert engine.decide(admin, Action.CHANNELS_MANAGE, target).allowed
    assert engine.decide(member, Action.BUDGETS_MANAGE, target).allowed is False
    assert engine.decide(admin, Action.BUDGETS_MANAGE, target).allowed


def test_mcp_shared_manage_needs_shared_or_all() -> None:
    engine = AuthorizationService()
    target = OrganizationTarget(organization_id=_ORG)
    assert engine.decide(_principal(), Action.MCP_MANAGE_SHARED, target).allowed is False
    assert engine.decide(
        _principal(role=OrgRoleName.BUILDER.value), Action.MCP_MANAGE_SHARED, target
    ).allowed
