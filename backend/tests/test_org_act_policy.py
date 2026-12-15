"""Organization admission (`org:act`) and `_admin_bypass` on execution identities."""

from dataclasses import replace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.db.models.user import User
from app.services.authz import Action, AuthorizationService, OrganizationTarget
from app.services.authz.engine import AuthorizationService as _Engine
from app.services.authz.engine import _admin_bypass
from app.services.authz.principals import PrincipalService
from app.services.authz.types import Credential, Execution, Principal, Reason

pytestmark = pytest.mark.anyio

_ORG = uuid4()
_USER = uuid4()


def _principal(
    *,
    role: str | None = "viewer",
    app_admin: bool = False,
    execution: Execution = Execution.REQUEST,
    credential: Credential = Credential.SESSION,
    deployment_admin_granted: bool = False,
) -> Principal:
    return Principal(
        subject_id=_USER,
        organization_id=_ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=execution,
        credential=credential,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=deployment_admin_granted,
    )


async def test_an_active_member_is_admitted() -> None:
    decision = await AuthorizationService(MagicMock()).authorize(
        _principal(role="editor"),
        Action.ORG_ACT,
        OrganizationTarget(organization_id=_ORG),
    )
    assert decision.allowed and decision.reason is Reason.ALLOWED


async def test_a_non_member_is_refused() -> None:
    decision = await AuthorizationService(MagicMock()).authorize(
        _principal(role=None, app_admin=False),
        Action.ORG_ACT,
        OrganizationTarget(organization_id=_ORG),
    )
    assert not decision.allowed and decision.reason is Reason.NOT_ADMITTED


async def test_a_non_member_app_admin_on_a_live_request_is_admitted() -> None:
    decision = await AuthorizationService(MagicMock()).authorize(
        _principal(role=None, app_admin=True, execution=Execution.REQUEST),
        Action.ORG_ACT,
        OrganizationTarget(organization_id=_ORG),
    )
    assert decision.allowed


def test_deferred_executions_never_get_admin_bypass() -> None:
    admin = _principal(app_admin=True, role="owner")
    for execution in (
        Execution.TRIGGER_FIRE,
        Execution.JOB,
        Execution.WORKFLOW_DISPATCH,
        Execution.CHANNEL,
    ):
        facts = replace(admin, execution=execution, credential=Credential.NONE)
        assert _admin_bypass(facts) is False
        # Account-admin remains a fact on the bag; bypass does not.
        projected = _Engine.project_context(facts)
        assert projected.is_app_admin is True
        assert projected.execution == execution.value


def test_socket_and_request_with_admin_project_bypass() -> None:
    for execution in (Execution.REQUEST, Execution.SOCKET):
        facts = _principal(
            role=None,
            app_admin=True,
            execution=execution,
            credential=Credential.SESSION,
        )
        assert _admin_bypass(facts) is True
        assert _Engine.project_context(facts).is_app_admin is True


async def test_a_non_member_app_admin_on_deferred_work_is_refused() -> None:
    for execution in (
        Execution.TRIGGER_FIRE,
        Execution.JOB,
        Execution.WORKFLOW_DISPATCH,
        Execution.CHANNEL,
    ):
        decision = await AuthorizationService(MagicMock()).authorize(
            _principal(role=None, app_admin=True, execution=execution),
            Action.ORG_ACT,
            OrganizationTarget(organization_id=_ORG),
        )
        assert not decision.allowed and decision.reason is Reason.NOT_ADMITTED


def test_socket_refresh_facts_match_the_socket_execution() -> None:
    user = User(id=_USER, is_app_admin=True)
    facts = PrincipalService.socket_refresh_facts(user, None, _ORG)

    assert facts.execution is Execution.SOCKET
    assert facts.credential is Credential.SESSION
