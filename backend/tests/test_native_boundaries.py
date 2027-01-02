"""Native sources join watches and routine policies without widening authority."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.exceptions import AuthorizationError, BadRequestError
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.mcp_connection import McpConnection
from app.services import routine_sources, watches
from app.services.authz import Principal, PrincipalService
from app.services.authz.types import Credential, Execution
from app.services.integrations import IntegrationService
from app.services.mcp_connection import McpConnectionService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def source(ctx, **changes):
    return McpConnection(
        **(
            {
                "id": uuid4(),
                "scope": "user",
                "user_id": ctx.user_id,
                "purpose": "account",
                "catalog_key": "odoo",
                "auth_type": "odoo",
                "is_enabled": True,
                "account_source_organization_id": ctx.organization_id,
                "name": "ERP",
                "label": "ERP",
                "url": "https://erp.example.com",
                "authorization_generation": uuid4(),
                "granted_scopes": ["odoo:read"],
            }
            | changes
        )
    )


async def test_watch_connection_choices_keep_accounts_in_the_active_organization(monkeypatch):
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    native = source(ctx)
    mcp = source(ctx, purpose="mcp", catalog_key="github")
    disabled = source(ctx, is_enabled=False)
    monkeypatch.setattr(
        watches.mcp_connection_repo, "list_for_user", AsyncMock(return_value=([mcp, disabled], 2))
    )
    monkeypatch.setattr(
        McpConnectionService,
        "list_accounts",
        AsyncMock(
            side_effect=lambda *args, **kwargs: [native] if kwargs["provider"] == "odoo" else []
        ),
    )
    result = await watches.WatchService(AsyncMock()).connections(ctx)
    assert [item.id for item in result] == [mcp.id, native.id]
    assert result[0].products == []
    assert set(result[1].products) == {
        "odoo_contacts",
        "odoo_crm",
        "odoo_sales",
        "odoo_accounting",
        "odoo_inventory",
        "odoo_projects",
    }
    monkeypatch.setattr(watches.mcp_connection_repo, "get_by_id", AsyncMock(return_value=native))
    assert (
        await watches.WatchService(AsyncMock())._own_connection(
            ctx.user_id, native.id, ctx.organization_id
        )
        is native
    )
    with pytest.raises(BadRequestError):
        await watches.WatchService(AsyncMock())._own_connection(ctx.user_id, native.id, uuid4())


@pytest.mark.parametrize("available,client_bound", [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize("account_count", [1, 2])
async def test_routine_review_records_native_account_and_client_generations(
    monkeypatch, available, client_bound, account_count
):
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    native = source(ctx)
    native_accounts = [native] + ([source(ctx)] if account_count == 2 else [])
    spec = AgentSpec(name="Monitor", capabilities=[CapabilityBindingSpec(id="odoo_contacts")])
    trigger = AgentTrigger(
        id=uuid4(),
        agent_id=uuid4(),
        organization_id=ctx.organization_id,
        created_by_user_id=ctx.user_id,
        trigger_type="event",
        event_source="odoo",
        event_config={"product_id": "odoo_contacts"},
        pinned_version_id=None,
        environment_id=None,
        project_id=None,
        connection_id=native.id,
        runs_as_creator=True,
    )
    monkeypatch.setattr(
        "app.services.channel_actions.granted_connections", AsyncMock(return_value={})
    )
    service = routine_sources.RoutineSourceService(AsyncMock())
    service.agents.get_runnable_spec = AsyncMock(return_value=(MagicMock(), spec, uuid4()))
    lookup = AsyncMock(
        return_value=native_accounts,
        side_effect=None if available else AuthorizationError(message="not shared"),
    )
    monkeypatch.setattr(IntegrationService, "binding_accounts", lookup)
    monkeypatch.setattr(
        routine_sources.mcp_connection_repo, "get_by_id", AsyncMock(return_value=native)
    )
    secret_id, generation = uuid4(), uuid4()
    monkeypatch.setattr(
        "app.services.mcp_connection.account_client_identity",
        lambda row: (ctx.organization_id, secret_id, generation) if client_bound else None,
    )
    snapshot = await service.snapshot(ctx, trigger)
    assert snapshot.policy.mirage_accounts[native.id] == native.authorization_generation
    if available:
        assert all(
            snapshot.policy.mirage_accounts[row.id] == row.authorization_generation
            for row in native_accounts
        )
    assert snapshot.policy.input_connection_id == native.id
    assert (secret_id in snapshot.policy.secret_sources) is client_bound
    assert bool(snapshot.unavailable) is not available


@pytest.mark.parametrize("enabled,available", [(True, True), (True, False), (False, True)])
async def test_native_portal_choices_are_filtered_by_binding_authority(
    monkeypatch, enabled, available
):
    from datetime import UTC, datetime

    from app.services import agent_trigger as trigger_module

    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    row = SimpleNamespace(
        id=uuid4(),
        purpose="account",
        name="ERP",
        label="ERP",
        catalog_key="odoo",
        account_email="company",
        granted_scopes=["odoo:read"],
        scope="user",
        account_authorized=True,
        authorization_expired=False,
        created_at=datetime.now(UTC),
        is_enabled=enabled,
        auth_type="odoo",
        last_status="ok",
    )
    service = trigger_module.AgentTriggerService(AsyncMock())
    service.connections.get_org_portal_grant = AsyncMock(return_value=None)
    service.connections.list_accounts = AsyncMock(
        side_effect=lambda *args, **kwargs: (
            [row] if kwargs["provider"] == "odoo" and not kwargs["for_organization"] else []
        )
    )
    service.connections.get_polled_connection = AsyncMock(
        return_value=row,
        side_effect=None if available else AuthorizationError(message="not shared"),
    )
    monkeypatch.setattr(
        trigger_module.organization_secret_repo,
        "list_org_visible_by_kind",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        trigger_module.mcp_connection_repo,
        "get_org_scoped_by_catalog_key",
        AsyncMock(return_value=None),
    )
    result = await service.list_portals(ctx)
    portal = next(item for item in result if item.key == "odoo_contacts")
    assert [item.id for item in portal.connection_choices] == (
        [row.id] if enabled and available else []
    )
    assert portal.connection_id == (row.id if enabled and available else None)


@pytest.mark.parametrize("available,enabled", [(False, True), (True, True), (False, False)])
async def test_agent_publication_checks_org_account_binding_access(monkeypatch, available, enabled):
    from app.services.agent_registry import AgentRegistryService

    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    check = AsyncMock(
        return_value=SimpleNamespace(auth_type="odoo", granted_scopes=["odoo:read", "odoo:write"]),
        side_effect=None if available else AuthorizationError(message="not shared"),
    )
    monkeypatch.setattr(IntegrationService, "binding_account", check)
    binding = CapabilityBindingSpec(
        id="odoo_contacts",
        enabled=enabled,
        config={"account": "organization", "connection_id": str(uuid4())},
    )
    result = await AgentRegistryService(AsyncMock())._binding_problems(ctx, binding)
    assert bool(result.messages) is (enabled and not available)
    assert check.await_count == int(enabled)


@pytest.mark.parametrize("disable_writes", [False, True])
async def test_agent_publication_refuses_enabled_tools_outside_the_selected_accounts_scopes(
    monkeypatch, disable_writes
):
    from app.services.agent_registry import AgentRegistryService
    from app.services.integrations import PRODUCTS

    row = SimpleNamespace(
        auth_type="oauth", granted_scopes=["https://www.googleapis.com/auth/gmail.readonly"]
    )
    monkeypatch.setattr(IntegrationService, "binding_account", AsyncMock(return_value=row))
    disabled = (
        [f"gmail_{op.id}" for op in PRODUCTS["gmail"].operations if op.side_effecting]
        if disable_writes
        else []
    )
    binding = CapabilityBindingSpec(
        id="gmail",
        config={
            "account": "organization",
            "connection_id": str(uuid4()),
            "disabled_tools": disabled,
        },
    )
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    result = await AgentRegistryService(AsyncMock())._binding_problems(ctx, binding)
    assert bool(result.messages) is (not disable_writes)


async def test_revoking_the_trigger_input_grant_blocks_polling_even_without_a_capability_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.agent_trigger import AgentTriggerService
    from app.services.integrations import authority
    from app.services.routine_sources import RoutineSourcesRequired

    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="builder",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    native = source(ctx, scope="org", organization_id=ctx.organization_id, user_id=None)
    # The trigger's account need not also occur in the agent's capabilities.
    spec = AgentSpec(name="Handle incoming record changes")
    trigger = AgentTrigger(
        id=uuid4(),
        agent_id=uuid4(),
        organization_id=ctx.organization_id,
        created_by_user_id=ctx.user_id,
        trigger_type="event",
        event_source="odoo",
        event_config={"product_id": "odoo_contacts"},
        connection_id=native.id,
        runs_as_creator=True,
    )
    monkeypatch.setattr(
        "app.services.channel_actions.granted_connections", AsyncMock(return_value={})
    )
    service = routine_sources.RoutineSourceService(AsyncMock())
    service.agents.get_runnable_spec = AsyncMock(return_value=(MagicMock(), spec, uuid4()))
    monkeypatch.setattr(
        routine_sources.mcp_connection_repo, "get_by_id", AsyncMock(return_value=native)
    )
    monkeypatch.setattr("app.services.mcp_connection.account_client_identity", lambda row: None)
    granted = AsyncMock()
    monkeypatch.setattr(authority, "authorize", granted)
    snapshot = await service.snapshot(ctx, trigger)
    assert snapshot.policy.input_connection_id == native.id and not snapshot.unavailable
    review = routine_sources.stored_review(
        snapshot,
        mode="reviewed",
        tools=(),
        delegates="ask",
        intent_hash=routine_sources.routine_intent(trigger),
    )
    trigger.approved_sources = review.model_dump(mode="json")
    assert await service.require_current(ctx, trigger, expected_id=review.id) == review
    granted.side_effect = AuthorizationError(
        message="This account is not available for you to bind"
    )
    with pytest.raises(RoutineSourcesRequired):
        await service.require_current(ctx, trigger, expected_id=review.id)
    assert granted.await_args.args[1] is native
    poller = AgentTriggerService(AsyncMock())
    poller.sources = service
    monkeypatch.setattr(PrincipalService, "for_trigger_fire", AsyncMock(return_value=ctx))
    token = AsyncMock()
    monkeypatch.setattr(McpConnectionService, "integration_access_token", token)
    assert not await poller._polled_source_current(trigger, native)
    token.assert_not_awaited()
