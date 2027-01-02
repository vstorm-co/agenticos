"""Authorization dispatch, tenant boundaries, notification content and artifact consent."""

from uuid import UUID, uuid4

import pytest

from app.core.permissions import OrgRoleName, Perm, Scope
from app.services.authz import (
    Action,
    ApiKeyIssuanceTarget,
    ArtifactConsentTarget,
    AuthorizationService,
    KnowledgeBaseTarget,
    MembershipTarget,
    NotificationContentTarget,
    OrganizationTarget,
    ParkedCallTarget,
    PrincipalService,
    Target,
)
from app.services.authz.types import Credential, Execution, Principal, Reason

_ORG = uuid4()
_USER = uuid4()
_OWNER = uuid4()


def _ctx(
    *,
    role: str = OrgRoleName.MEMBER.value,
    app_admin: bool = False,
    key_scopes: frozenset[Perm] | None = None,
    api_key_id=None,
    user_id=_USER,
) -> Principal:
    credential = Credential.API_KEY if api_key_id is not None else Credential.SESSION
    return Principal(
        user_id=user_id,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        api_key_id=api_key_id,
        key_scopes=key_scopes,
        credential=credential,
        execution=Execution.REQUEST,
        impersonator_id=None,
        deployment_admin_granted=False,
    )


def _principal(
    *,
    role: str | None = OrgRoleName.MEMBER.value,
    app_admin: bool = False,
    credential: Credential = Credential.SESSION,
    key_scopes: frozenset[Perm] | None = None,
    deployment_admin: bool = False,
    subject_id: UUID = _USER,
    org_id=_ORG,
) -> Principal:
    return Principal(
        user_id=subject_id,
        organization_id=org_id,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=Execution.REQUEST,
        credential=credential,
        impersonator_id=None,
        key_scopes=key_scopes,
        deployment_admin_granted=deployment_admin,
    )


def test_notification_org_admin_content_owner_with_org_settings() -> None:
    engine = AuthorizationService()
    principal = _principal(role=OrgRoleName.OWNER.value)
    decision = engine.decide(
        principal,
        Action.NOTIFICATION_ORG_ADMIN_CONTENT,
        NotificationContentTarget(organization_id=_ORG),
    )
    assert decision.allowed


def test_notification_org_admin_content_member_refused() -> None:
    engine = AuthorizationService()
    principal = _principal(role=OrgRoleName.MEMBER.value)
    decision = engine.decide(
        principal,
        Action.NOTIFICATION_ORG_ADMIN_CONTENT,
        NotificationContentTarget(organization_id=_ORG),
    )
    assert not decision.allowed
    assert decision.reason is Reason.NOT_ADMITTED


def test_notification_org_admin_content_key_needs_org_settings_in_scope() -> None:
    engine = AuthorizationService()
    principal = _principal(
        role=OrgRoleName.OWNER.value,
        credential=Credential.API_KEY,
        key_scopes=frozenset({Perm.ORG_SETTINGS}),
    )
    decision = engine.decide(
        principal,
        Action.NOTIFICATION_ORG_ADMIN_CONTENT,
        NotificationContentTarget(organization_id=_ORG),
    )
    assert decision.allowed


def test_artifact_confirm_owner_allowed() -> None:
    engine = AuthorizationService()
    principal = _principal(subject_id=_OWNER, role=OrgRoleName.MEMBER.value)
    decision = engine.decide(
        principal,
        Action.ARTIFACT_CONFIRM_DATA,
        ArtifactConsentTarget(
            organization_id=_ORG, owner_user_id=_OWNER, artifacts_edit_scope=Scope.NONE
        ),
    )
    assert decision.allowed


def test_artifact_confirm_admin_with_edit_all_allowed() -> None:
    engine = AuthorizationService()
    principal = _principal(role=OrgRoleName.ADMIN.value)
    decision = engine.decide(
        principal,
        Action.ARTIFACT_CONFIRM_DATA,
        ArtifactConsentTarget(
            organization_id=_ORG, owner_user_id=_OWNER, artifacts_edit_scope=Scope.ALL
        ),
    )
    assert decision.allowed


def test_artifact_confirm_api_key_refused_not_in_person() -> None:
    engine = AuthorizationService()
    principal = _principal(
        subject_id=_OWNER,
        role=OrgRoleName.OWNER.value,
        credential=Credential.API_KEY,
        key_scopes=frozenset({Perm.ARTIFACTS_EDIT}),
    )
    decision = engine.decide(
        principal,
        Action.ARTIFACT_CONFIRM_DATA,
        ArtifactConsentTarget(
            organization_id=_ORG, owner_user_id=_OWNER, artifacts_edit_scope=Scope.ALL
        ),
    )
    assert not decision.allowed
    assert decision.reason is Reason.NOT_IN_PERSON


def test_artifact_confirm_uses_the_session_principal() -> None:
    ctx = _ctx(role=OrgRoleName.ADMIN.value, user_id=_OWNER)
    principal = ctx
    decision = AuthorizationService().decide(
        principal,
        Action.ARTIFACT_CONFIRM_DATA,
        ArtifactConsentTarget(
            organization_id=ctx.organization_id,
            owner_user_id=_OWNER,
            artifacts_edit_scope=PrincipalService.scope_for(ctx, Perm.ARTIFACTS_EDIT),
        ),
    )
    assert decision.allowed


@pytest.mark.anyio
@pytest.mark.parametrize("action", list(Action))
async def test_an_action_refuses_an_unrelated_target(action: Action) -> None:
    principal = _principal(role="owner", app_admin=True)
    org_wide = {
        Action.ORG_ACT,
        Action.CHANNELS_MANAGE,
        Action.BUDGETS_MANAGE,
        Action.INVITATIONS_LIST,
        Action.MCP_MANAGE_SHARED,
        Action.EVALS_VIEW,
        Action.MEMORY_READ_SHARED,
        Action.MEMORY_WRITE_SHARED,
        Action.MEMORY_READ_OWN,
        Action.MEMORY_WRITE_OWN,
        Action.PROMOTIONS_OVERRIDE,
        Action.WORKSPACES_VIEW,
        Action.WORKSPACES_LIST,
        Action.EVALS_SAVE_SUITE,
        Action.MEMORY_ERASE,
        Action.MEMORY_INSPECT,
        Action.TELEPHONY_CONSENT,
        Action.TELEPHONY_READ,
        Action.INVITATIONS_REVOKE,
        Action.ARTIFACT_CHANGE_OWNER,
        Action.TABLE_VIEWS_MANAGE,
        Action.DEPLOYMENT_ADMIN,
        Action.TABLES_MANAGE,
        Action.EVALS_RUN,
    }
    target = MembershipTarget(_ORG) if action in org_wide else OrganizationTarget(_ORG)
    engine = AuthorizationService()
    assert engine.decide(principal, action, target).reason is Reason.NOT_ADMITTED
    assert (await engine.authorize(principal, action, target)).reason is Reason.NOT_ADMITTED


_OTHER = uuid4()
_PARKED = ParkedCallTarget(_OTHER, _USER, "lookup", always_asks=False, platform_call=False)
_MEMBERSHIP = MembershipTarget(
    _OTHER, target_role="member", new_role="viewer", offered_role="member"
)


@pytest.mark.parametrize(
    ("action", "target"),
    [
        (Action.ORG_ACT, OrganizationTarget(_OTHER)),
        (Action.MEMBER_REMOVE, _MEMBERSHIP),
        (Action.MEMBER_CHANGE_ROLE, _MEMBERSHIP),
        (Action.MEMBER_INVITE, _MEMBERSHIP),
        (Action.MEMBER_LEAVE, _MEMBERSHIP),
        (Action.MEMBER_TRANSFER, _MEMBERSHIP),
        (Action.APPROVALS_APPROVE, _PARKED),
        (Action.APPROVALS_REJECT, _PARKED),
        (Action.API_KEY_ISSUE, ApiKeyIssuanceTarget(_OTHER)),
        (Action.ARTIFACT_CONFIRM_DATA, ArtifactConsentTarget(_OTHER, _USER, Scope.ALL)),
        (Action.NOTIFICATION_ORG_ADMIN_CONTENT, NotificationContentTarget(_OTHER)),
    ],
)
def test_an_owner_cannot_reuse_their_role_in_another_organization(
    action: Action, target: Target
) -> None:
    decision = AuthorizationService().decide(_principal(role="owner"), action, target)
    assert decision.reason is Reason.NOT_ADMITTED


def test_an_app_admin_without_membership_may_read_the_scope_catalog() -> None:
    decision = AuthorizationService().decide(
        _principal(role=None, app_admin=True),
        Action.API_KEY_SCOPE_CATALOG,
        ApiKeyIssuanceTarget(_ORG),
    )
    assert decision.allowed


def test_an_app_admin_without_membership_cannot_issue_role_scopes() -> None:
    decision = AuthorizationService().decide(
        _principal(role=None, app_admin=True),
        Action.API_KEY_ISSUE,
        ApiKeyIssuanceTarget(_ORG, requested_scopes=frozenset({Perm.AGENTS_VIEW})),
    )
    assert decision.reason is Reason.NO_ACTIVE_MEMBER


@pytest.mark.anyio
@pytest.mark.parametrize("action", [Action.CLASSIFY_GAPS, Action.REQUEST_GAP_CLASSIFICATION])
async def test_classification_requires_a_membership_even_for_an_app_admin(action: Action) -> None:
    decision = await AuthorizationService().authorize(
        _principal(role=None, app_admin=True), action, KnowledgeBaseTarget(uuid4(), None)
    )
    assert decision.reason is Reason.NO_ACTIVE_MEMBER


@pytest.mark.parametrize("unknown", ["future:unsupported"])
def test_unrecognized_actions_are_programming_errors(unknown: Action) -> None:
    with pytest.raises(AssertionError):
        AuthorizationService().decide(_principal(), unknown, OrganizationTarget(_ORG))
