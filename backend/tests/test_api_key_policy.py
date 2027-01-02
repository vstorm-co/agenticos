"""API-key issuance policy: grantable scopes never use the app-admin bypass (F-901)."""

from uuid import uuid4

from app.core.permissions import OrgRoleName, Perm
from app.services.authz.api_key_policy import (
    grantable_scopes,
    may_issue_scopes,
    refused_scopes,
)


def test_viewer_cannot_grant_runs_view() -> None:
    assert Perm.RUNS_VIEW not in grantable_scopes(role=OrgRoleName.VIEWER.value)
    assert refused_scopes(role=OrgRoleName.VIEWER.value, requested=frozenset({Perm.RUNS_VIEW})) == [
        Perm.RUNS_VIEW.value
    ]


def test_member_can_grant_what_role_holds() -> None:
    held = grantable_scopes(role=OrgRoleName.MEMBER.value)
    assert Perm.AGENTS_VIEW in held
    assert Perm.API_KEYS_CREATE not in held
    assert may_issue_scopes(
        role=OrgRoleName.MEMBER.value,
        requested=frozenset({Perm.AGENTS_VIEW}),
        impersonator_id=None,
    )


def test_grantable_scopes_intersect_key_ceiling() -> None:
    role = OrgRoleName.OWNER.value
    role_held = grantable_scopes(role=role)
    assert Perm.RUNS_VIEW in role_held
    narrow = frozenset({Perm.AGENTS_VIEW})
    held = grantable_scopes(role=role, key_scopes=narrow)
    assert held == narrow & role_held
    assert Perm.RUNS_VIEW not in held
    assert not may_issue_scopes(
        role=role,
        requested=frozenset({Perm.RUNS_VIEW}),
        impersonator_id=None,
        key_scopes=narrow,
    )
    assert may_issue_scopes(
        role=role,
        requested=frozenset({Perm.AGENTS_VIEW}),
        impersonator_id=None,
        key_scopes=narrow,
    )


def test_personal_mcp_refused_while_impersonating() -> None:
    role = OrgRoleName.MEMBER.value
    scopes = frozenset({Perm.MCP_PERSONAL_USE})
    if Perm.MCP_PERSONAL_USE not in grantable_scopes(role=role):
        return
    assert not may_issue_scopes(role=role, requested=scopes, impersonator_id=uuid4())
    assert may_issue_scopes(role=role, requested=scopes, impersonator_id=None)
