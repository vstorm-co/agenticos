"""Named engine helpers: app_admin_bypass and effective_permissions."""

from uuid import uuid4

from app.core.permissions import OrgRoleName, Perm, Scope
from app.services.authz.policies import (
    app_admin_bypass,
    current_scope,
    effective_permissions,
    grantable_for_issuance,
)
from app.services.authz.types import Credential, Execution, Principal

_ORG = uuid4()
_USER = uuid4()


def _principal(
    *,
    role: str | None = OrgRoleName.MEMBER.value,
    app_admin: bool = False,
    execution: Execution = Execution.REQUEST,
    credential: Credential = Credential.SESSION,
    deployment_admin: bool = False,
    key_scopes: frozenset[Perm] | None = None,
) -> Principal:
    resolved_execution = execution if isinstance(execution, Execution) else Execution(execution)
    return Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=resolved_execution,
        credential=credential,
        impersonator_id=None,
        key_scopes=key_scopes,
        deployment_admin_granted=deployment_admin,
    )


def test_job_never_gets_bypass() -> None:
    p = _principal(app_admin=True, execution=Execution.JOB)
    assert not app_admin_bypass(p)
    assert current_scope(p, Perm.RUNS_VIEW) is Scope.NONE or current_scope(
        p, Perm.RUNS_VIEW
    ) == effective_permissions(role=OrgRoleName.MEMBER.value, key_scopes=None, bypass=False).get(
        Perm.RUNS_VIEW, Scope.NONE
    )


def test_session_app_admin_gets_bypass() -> None:
    p = _principal(app_admin=True, role=OrgRoleName.VIEWER.value)
    assert app_admin_bypass(p)
    assert current_scope(p, Perm.RUNS_VIEW) is Scope.ALL


def test_key_needs_deployment_admin_for_bypass() -> None:
    plain = _principal(
        app_admin=True,
        credential=Credential.API_KEY,
        key_scopes=frozenset({Perm.AGENTS_VIEW}),
        deployment_admin=False,
    )
    assert not app_admin_bypass(plain)
    granted = _principal(
        app_admin=True,
        credential=Credential.API_KEY,
        key_scopes=frozenset({Perm.AGENTS_VIEW}),
        deployment_admin=True,
    )
    assert app_admin_bypass(granted)


def test_issuance_ignores_app_admin() -> None:
    assert Perm.RUNS_VIEW not in grantable_for_issuance(
        role=OrgRoleName.VIEWER.value, account_is_app_admin=True
    )


def test_holds_uses_engine_bypass_not_construction_flag() -> None:
    """M6: account admin is a fact; execution decides bypass (not construction flag)."""
    from app.services.authz import PrincipalService
    from app.services.authz.types import Execution

    ctx = Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role=OrgRoleName.VIEWER.value,
        account_is_app_admin=True,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert PrincipalService.holds(ctx, Perm.RUNS_VIEW)
    assert PrincipalService.app_admin_bypass_for(ctx)
    job = Principal(
        user_id=_USER,
        organization_id=_ORG,
        active_member_role=OrgRoleName.VIEWER.value,
        account_is_app_admin=True,
        execution=Execution.JOB,
        credential=Credential.NONE,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    assert not PrincipalService.holds(job, Perm.RUNS_VIEW)
    assert not PrincipalService.app_admin_bypass_for(job)
    assert not PrincipalService.holds(ctx, Perm.RUNS_VIEW, execution=Execution.JOB)


def test_holds_anonymous_is_false() -> None:
    from app.services.authz import PrincipalService

    assert not PrincipalService.holds(Principal.anonymous(_ORG), Perm.MEMBERS_VIEW)
