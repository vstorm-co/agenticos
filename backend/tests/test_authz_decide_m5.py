"""Synchronous `decide` paths for notification content and artifact confirm (M5)."""

from uuid import UUID, uuid4

from app.core.permissions import OrgRoleName, Perm, Scope
from app.services.authz import (
    Action,
    ArtifactConsentTarget,
    AuthorizationService,
    NotificationContentTarget,
    PrincipalService,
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
