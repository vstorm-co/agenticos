"""In-person and personal-consent policy: roles alone cannot express these rules."""

from dataclasses import replace
from uuid import uuid4

import pytest

from app.core.permissions import OrgRoleName, Perm, Scope
from app.services.authz import personal_policy as policy
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

_ORG = uuid4()
_PERSON = uuid4()
_OTHER = uuid4()


def _ctx(**changes) -> Principal:
    base = Principal(
        user_id=_PERSON,
        organization_id=_ORG,
        active_member_role=OrgRoleName.MEMBER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    return replace(base, **changes) if changes else base


def test_session_is_in_person() -> None:
    assert policy.in_person_for(_ctx())


def test_personal_consent_key_is_in_person() -> None:
    assert policy.in_person_for(
        _ctx(api_key_id=uuid4(), key_scopes=frozenset({Perm.PERSONAL_CONSENT}))
    )


def test_ordinary_key_is_not_in_person() -> None:
    assert not policy.in_person_for(
        _ctx(api_key_id=uuid4(), key_scopes=frozenset({Perm.AGENTS_VIEW}))
    )


def test_session_as_themselves_refuses_every_key() -> None:
    assert policy.as_themselves(_ctx())
    assert not policy.as_themselves(
        _ctx(api_key_id=uuid4(), key_scopes=frozenset({Perm.PERSONAL_CONSENT}))
    )


def test_consenting_needs_no_impersonator() -> None:
    assert policy.consenting_for(_ctx(), impersonator_id=None)
    assert not policy.consenting_for(_ctx(), impersonator_id=uuid4())


def test_is_person_is_creator_in_person() -> None:
    assert policy.is_person_for(_ctx(), _PERSON)
    assert not policy.is_person_for(_ctx(), _OTHER)
    assert not policy.is_person_for(_ctx(), _PERSON, impersonator_id=uuid4())


def test_may_confirm_page_data_owner_or_edit_all() -> None:
    assert policy.may_confirm_page_data_for(_ctx(), owner_user_id=_PERSON)
    admin = _ctx(active_member_role=OrgRoleName.ADMIN.value)
    assert policy.may_confirm_page_data_for(admin, owner_user_id=_OTHER)
    assert not policy.may_confirm_page_data(
        as_themselves=True,
        user_id=_PERSON,
        owner_user_id=_OTHER,
        artifacts_edit_scope=Scope.OWN,
    )


def test_explicit_impersonation_prevents_personal_consent() -> None:
    assert not policy.as_themselves(_ctx(), impersonator_id=_OTHER)


def test_auth_context_thin_wrappers() -> None:
    ctx = _ctx(api_key_id=uuid4(), key_scopes=frozenset({Perm.PERSONAL_CONSENT}))
    assert policy.in_person_for(ctx)
    assert not policy.delegates_personal_mcp_for(ctx)
    delegated = _ctx(
        api_key_id=uuid4(),
        key_scopes=frozenset({Perm.MCP_PERSONAL_USE, Perm.AGENTS_RUN}),
    )
    assert policy.delegates_personal_mcp_for(delegated)


@pytest.mark.parametrize(
    ("changes", "ok"),
    [
        ({}, True),
        ({"api_key_id": uuid4(), "key_scopes": frozenset({Perm.PERSONAL_CONSENT})}, True),
        ({"subject_is_publisher_fallback": True}, False),
        ({"routine_id": uuid4()}, False),
        ({"user_id": None}, False),
    ],
)
def test_consenting_matches_legacy_sites(changes, ok) -> None:
    assert policy.consenting_for(_ctx(**changes), impersonator_id=None) is ok
