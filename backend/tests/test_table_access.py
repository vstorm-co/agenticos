"""Who may reach a virtual table: the role matrix and grants for the TABLE resource type."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.permissions import OrgRoleName, Perm, Scope
from app.db.models.resource_grant import GrantLevel, Visibility
from app.services.authz import (
    Action,
    AuthorizationService,
    Principal,
    PrincipalService,
    TableTarget,
)
from app.services.authz.types import Credential, Execution
from app.services.authz.types import Principal, Execution, Credential

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _ctx(role: str) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _table(ctx: Principal, *, owner: uuid.UUID | None = None):
    table = MagicMock()
    table.id = uuid.uuid4()
    table.organization_id = ctx.organization_id
    table.owner_user_id = owner or uuid.uuid4()
    table.visibility = Visibility.PRIVATE.value
    return table


def _grant(level: GrantLevel | None):
    return patch(
        "app.services.authz.shareable.resource_grant_repo.get_level",
        new=AsyncMock(return_value=level),
    )


async def _allows(ctx: Principal, table, action: Action) -> bool:
    decision = await AuthorizationService(MagicMock()).authorize(
        ctx, action, TableTarget(table_id=table.id, row=table)
    )
    return decision.allowed


def test_creating_a_table_is_a_global_permission_and_not_every_role_holds_it():
    creators = {
        role
        for role in OrgRoleName
        if PrincipalService.holds(
            Principal(
                user_id=uuid.uuid4(),
                organization_id=uuid.uuid4(),
                active_member_role=role,
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            ),
            Perm.TABLES_CREATE,
        )
    }
    assert creators == {
        OrgRoleName.OWNER,
        OrgRoleName.ADMIN,
        OrgRoleName.BUILDER,
        OrgRoleName.MEMBER,
    }


def test_a_viewer_and_an_operator_never_edit_a_table_by_role():
    for role in (OrgRoleName.VIEWER, OrgRoleName.OPERATOR):
        assert PrincipalService.scope_for(_ctx(role), Perm.TABLES_EDIT) is Scope.NONE


async def test_a_member_edits_their_own_table_but_not_a_colleagues():
    ctx = _ctx(OrgRoleName.MEMBER)
    with _grant(None):
        assert await _allows(ctx, _table(ctx, owner=ctx.user_id), Action.TABLES_EDIT)
        assert not await _allows(ctx, _table(ctx), Action.TABLES_EDIT)


async def test_an_edit_grant_widens_a_viewer_on_one_table_and_a_read_grant_does_not():
    ctx = _ctx(OrgRoleName.VIEWER)
    table = _table(ctx)
    with _grant(GrantLevel.EDIT):
        assert await _allows(ctx, table, Action.TABLES_EDIT)
    with _grant(GrantLevel.READ):
        assert await _allows(ctx, table, Action.TABLES_VIEW)
        assert not await _allows(ctx, table, Action.TABLES_EDIT)


async def test_another_organizations_table_is_refused_even_to_an_owner():
    ctx = _ctx(OrgRoleName.OWNER)
    table = _table(ctx)
    table.organization_id = uuid.uuid4()
    with _grant(GrantLevel.EDIT):
        assert not await _allows(ctx, table, Action.TABLES_VIEW)


@pytest.fixture(autouse=True)
def ordinary_tables_only(monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setattr("app.repositories.task.for_table", AsyncMock(return_value=None))
