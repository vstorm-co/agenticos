"""API-key issuance decisions (`api_key:create`, `api_key:scope_catalog`)."""

from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest

from app.core.permissions import OrgRoleName, Perm
from app.services.api_key_policy import grantable_scopes
from app.services.authz import Action, ApiKeyIssuanceTarget, AuthorizationService
from app.services.authz.types import Credential, Execution, Principal, Reason

pytestmark = pytest.mark.anyio

_ORG = uuid4()
_USER = uuid4()


def _principal(
    *,
    role: str | None = OrgRoleName.MEMBER,
    impersonator_id: UUID | None = None,
    key_scopes: frozenset[Perm] | None = None,
    credential: Credential = Credential.SESSION,
) -> Principal:
    return Principal(
        subject_id=_USER,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=credential,
        impersonator_id=impersonator_id,
        key_scopes=key_scopes,
        deployment_admin_granted=False,
    )


def _decide(
    principal: Principal,
    action: Action,
    *,
    requested: frozenset[Perm] = frozenset(),
):
    return AuthorizationService(MagicMock()).decide(
        principal,
        action,
        ApiKeyIssuanceTarget(organization_id=_ORG, requested_scopes=requested),
    )


def test_a_member_cannot_issue_scopes_the_role_lacks() -> None:
    decision = _decide(
        _principal(role=OrgRoleName.MEMBER),
        Action.API_KEY_ISSUE,
        requested=frozenset({Perm.RUNS_VIEW}),
    )
    assert not decision.allowed and decision.reason is Reason.SCOPE_NOT_HELD


def test_member_can_issue_scopes_the_role_holds() -> None:
    decision = _decide(
        _principal(role=OrgRoleName.MEMBER),
        Action.API_KEY_ISSUE,
        requested=frozenset({Perm.AGENTS_VIEW}),
    )
    assert decision.allowed and decision.reason is Reason.ALLOWED


def test_personal_mcp_under_impersonation_is_refused() -> None:
    role = OrgRoleName.MEMBER
    if Perm.MCP_PERSONAL_USE not in grantable_scopes(role=role):
        pytest.skip("role does not hold mcp:personal:use")
    decision = _decide(
        _principal(role=role, impersonator_id=uuid4()),
        Action.API_KEY_ISSUE,
        requested=frozenset({Perm.MCP_PERSONAL_USE}),
    )
    assert not decision.allowed and decision.reason is Reason.IMPERSONATION


def test_viewer_scope_catalog_is_admitted_at_engine_grantable_stays_role_only() -> None:
    """Route `require(api_keys:create)` gates admission; engine catalog Decision is open.

    F-901: grantable scopes still come from the Viewer role (empty of runs:view).
    """
    decision = _decide(_principal(role=OrgRoleName.VIEWER), Action.API_KEY_SCOPE_CATALOG)
    assert decision.allowed
    assert Perm.RUNS_VIEW not in grantable_scopes(role=OrgRoleName.VIEWER)


def test_member_may_read_scope_catalog() -> None:
    decision = _decide(_principal(role=OrgRoleName.MEMBER), Action.API_KEY_SCOPE_CATALOG)
    assert decision.allowed


def test_key_without_api_keys_create_cannot_issue_or_read_catalog() -> None:
    principal = _principal(
        role=OrgRoleName.OWNER,
        credential=Credential.API_KEY,
        key_scopes=frozenset({Perm.AGENTS_VIEW}),
    )
    assert not _decide(principal, Action.API_KEY_SCOPE_CATALOG).allowed
    decision = _decide(
        principal,
        Action.API_KEY_ISSUE,
        requested=frozenset({Perm.AGENTS_VIEW}),
    )
    assert not decision.allowed and decision.reason is Reason.MISSING_PERMISSION


def test_owner_role_with_narrow_key_cannot_issue_wider_scopes() -> None:
    principal = _principal(
        role=OrgRoleName.OWNER,
        credential=Credential.API_KEY,
        key_scopes=frozenset({Perm.AGENTS_VIEW, Perm.API_KEYS_CREATE}),
    )
    decision = _decide(
        principal,
        Action.API_KEY_ISSUE,
        requested=frozenset({Perm.RUNS_VIEW}),
    )
    assert not decision.allowed and decision.reason is Reason.SCOPE_NOT_HELD
