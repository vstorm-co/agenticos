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
    return Principal(
        subject_id=_USER,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=execution,
        credential=credential,
        impersonator_id=None,
        key_scopes=key_scopes,
        deployment_admin_granted=deployment_admin,
    )


def test_job_never_gets_bypass() -> None:
    p = _principal(app_admin=True, execution=Execution.JOB)
    assert not app_admin_bypass(p)
    assert current_scope(p, Perm.RUNS_VIEW) is Scope.NONE or (
        current_scope(p, Perm.RUNS_VIEW)
        == effective_permissions(role=OrgRoleName.MEMBER.value, key_scopes=None, bypass=False).get(
            Perm.RUNS_VIEW, Scope.NONE
        )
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
