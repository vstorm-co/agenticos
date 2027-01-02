"""Release boundaries preserve reviewed instructions and orphaned delivery semantics."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call
from uuid import uuid4

import pytest

from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def test_inbox_delivery_changes_the_reviewed_routine_intent():
    from app.db.models.agent_trigger import AgentTrigger
    from app.services.routine_sources import routine_intent

    trigger = AgentTrigger(prompt="Check", result_mode="report")
    original = routine_intent(trigger)
    trigger.result_mode = "inbox"
    assert routine_intent(trigger) != original


async def test_missing_notifications_fail_a_claim_instead_of_attempting_delivery(monkeypatch):
    from app.services import notification_delivery

    now = datetime.now(UTC)
    receipt = MagicMock(id=uuid4(), claimed_at=now, status="pending", channel="email", attempts=1)
    monkeypatch.setattr(
        notification_delivery.notification_repo, "get_delivery", AsyncMock(return_value=receipt)
    )
    monkeypatch.setattr(
        notification_delivery.notification_repo, "get_notification", AsyncMock(return_value=None)
    )
    settle = AsyncMock()
    monkeypatch.setattr(notification_delivery.notification_repo, "settle_delivery", settle)
    assert (
        await notification_delivery.NotificationDeliveryService(AsyncMock()).send_and_settle(
            receipt.id, claimed_at=now
        )
        == "failed"
    )
    assert settle.await_args.kwargs["last_error"] == "notification missing"


@pytest.mark.parametrize("full", [False, True])
async def test_run_retention_caps_rag_calls_and_device_waits_independently(monkeypatch, full):
    from app.services import retention

    db = MagicMock()
    service = retention.RetentionService(db)
    service._purge_batch = AsyncMock(return_value=0)
    monkeypatch.setattr(retention, "MAX_BATCHES", 2)
    deleted = AsyncMock(side_effect=[retention.BATCH, retention.BATCH if full else 0])
    rag_batches = [retention.BATCH, retention.BATCH] if full else [7]
    calls = AsyncMock(side_effect=rag_batches)
    monkeypatch.setattr(retention.rag_call_repo, "delete_expired", calls)
    monkeypatch.setattr(retention.retention_repo, "delete_finished_device_waits", deleted)
    result = retention.SweepResult(organization_id=uuid4())
    cutoff = datetime.now(UTC)
    await service._purge("runs", result, cutoff=cutoff)
    expected = call(
        db, organization_id=result.organization_id, cutoff=cutoff, limit=retention.BATCH
    )
    assert calls.await_args_list == [expected] * len(rag_batches)
    assert result.removed["rag_model_calls"] == sum(rag_batches)
    assert result.removed["routine_device_waits"] == retention.BATCH * (2 if full else 1)
    assert deleted.await_count == 2
    assert deleted.await_args.kwargs["cutoff"] == cutoff


async def test_maintenance_without_an_attribution_agent_never_spends_tokens():
    from app.services.proactive._thinker import ProactiveThinker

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
        custom_role_id=None,
        role_perms=None,
    )
    assert (
        await ProactiveThinker(AsyncMock()).think(
            ctx, feature="maintenance", output_type=str, instructions="Check", prompt="Check"
        )
        is None
    )


@pytest.mark.parametrize("active", [False, True])
async def test_workflow_email_polling_checks_current_active_provider_exposures(monkeypatch, active):
    from app.services import workflow_exposure

    read = AsyncMock(return_value=[MagicMock()] if active else [])
    monkeypatch.setattr(workflow_exposure.workflow_exposure_repo, "list_active", read)
    result = await workflow_exposure.WorkflowExposureService(AsyncMock()).has_polled_email(
        organization_id=uuid4(), source="gmail"
    )
    assert result is active
    assert read.await_args.kwargs["adapter"] == "gmail"


@pytest.mark.parametrize("same_tenant", [False, True])
async def test_managed_table_scope_overrides_broad_visibility_without_cross_tenant_leaks(
    monkeypatch, same_tenant
):
    from app.repositories import task as task_repo
    from app.services import task_access
    from app.services.authz import Action, AuthorizationService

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
        custom_role_id=None,
        role_perms=None,
    )
    resource = SimpleNamespace(
        id=uuid4(),
        organization_id=ctx.organization_id if same_tenant else uuid4(),
        owner_user_id=ctx.user_id,
    )
    monkeypatch.setattr(
        "app.services.authz.list_reach.resource_grant_repo.list_shared_ids",
        AsyncMock(return_value=[resource.id]),
    )
    lookup = AsyncMock(return_value={resource.id: SimpleNamespace()} if same_tenant else {})
    monkeypatch.setattr(task_repo, "for_tables", lookup)
    check = AsyncMock(return_value=False)
    monkeypatch.setattr(task_access, "board_allows", check)
    assert (
        await AuthorizationService(AsyncMock()).accessible_ids(ctx, Action.TABLES_VIEW, [resource])
        == set()
    )
    assert lookup.await_args.args[1] == [resource.id]
    assert lookup.await_args.args[2] == ctx.organization_id
    assert check.await_count == int(same_tenant)


@pytest.mark.parametrize("change", ["missing", "tenant"])
async def test_case_task_lock_does_not_touch_another_tenants_table(monkeypatch, change):
    from app.repositories import task, virtual_table_repo

    db = AsyncMock()
    db.get.return_value = None if change == "missing" else SimpleNamespace(organization_id=uuid4())
    monkeypatch.setattr(
        task, "for_outcome", AsyncMock(return_value=SimpleNamespace(board_id=uuid4()))
    )
    read = AsyncMock()
    monkeypatch.setattr(virtual_table_repo, "get_table", read)
    await task.lock_case_task(db, uuid4(), uuid4())
    read.assert_not_awaited()


async def test_a_disappeared_finding_receipt_is_an_explicit_delivery_failure(monkeypatch):
    from app.schemas.routine_notifications import RoutineFinding
    from app.services import routine_delivery

    monkeypatch.setattr(routine_delivery.suggestion_repo, "propose", AsyncMock(return_value=None))
    monkeypatch.setattr(routine_delivery.suggestion_repo, "for_key", AsyncMock(return_value=None))
    with pytest.raises(RuntimeError, match="finding disappeared"):
        await routine_delivery.RoutineFindingService(AsyncMock()).publish(
            run=MagicMock(organization_id=uuid4()),
            user_id=uuid4(),
            origin_id=uuid4(),
            origin_kind="watch",
            item=RoutineFinding(key="mail", revision="v1", title="Review", content="Draft"),
            notify=True,
        )


@pytest.mark.parametrize("status", [None, "resolved"])
async def test_resolving_a_missing_or_already_final_task_case_does_not_move_it(monkeypatch, status):
    from app.repositories import task
    from app.services import outcome

    monkeypatch.setattr(
        task,
        "case",
        AsyncMock(return_value=None if status is None else SimpleNamespace(status=status)),
    )
    move = AsyncMock()
    monkeypatch.setattr(outcome.OutcomeService, "_move", move)
    await outcome.OutcomeService(AsyncMock()).resolve_task(uuid4(), organization_id=uuid4())
    move.assert_not_awaited()


async def test_invalid_finding_source_metadata_is_not_presented_as_a_resumable_draft(monkeypatch):
    from app.services import outcome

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
        custom_role_id=None,
        role_perms=None,
    )
    monkeypatch.setattr(outcome.OutcomeService, "_require_private_chat", AsyncMock())
    monkeypatch.setattr(
        outcome.suggestion_repo,
        "finding_sources",
        AsyncMock(return_value={uuid4(): {"source_item_id": None, "revision": "one"}}),
    )
    assert await outcome.OutcomeService(AsyncMock()).finding_sources(ctx, []) == {}


async def test_a_watch_without_a_source_policy_cannot_lend_an_mcp_tool():
    from pydantic_ai.tools import ToolDefinition

    from app.agents.mcp import MCP_ORIGIN, McpSourceIdentity, McpToolOrigin
    from app.services.routine_authority import RoutineAuthority

    identity = McpSourceIdentity(
        endpoint_hash="a" * 64, authorization_generation=uuid4(), tool_prefix="source"
    )
    authority = RoutineAuthority(
        routine_id=uuid4(),
        organization_id=uuid4(),
        user_id=uuid4(),
        root_agent_id=uuid4(),
        role="owner",
        acts_as_creator=False,
        routine_kind="watch",
    )
    assert not authority.allows_tool(
        ToolDefinition(name="read", metadata={MCP_ORIGIN: McpToolOrigin(uuid4(), identity, "read")})
    )


async def test_matching_mcp_account_without_reviewed_tools_cannot_lend_authority():
    from app.agents.mcp import McpSourceIdentity, McpToolOrigin
    from app.services.routine_authority import RoutineAuthority
    from app.services.routine_sources import RoutineSourcesRequired

    connection = uuid4()
    identity = McpSourceIdentity(
        endpoint_hash="a" * 64, authorization_generation=uuid4(), tool_prefix="source"
    )
    authority = RoutineAuthority(
        routine_id=uuid4(),
        organization_id=uuid4(),
        user_id=uuid4(),
        root_agent_id=uuid4(),
        role="owner",
        acts_as_creator=False,
        mcp_sources={connection: identity},
    )
    with pytest.raises(RoutineSourcesRequired):
        await authority._mcp_in(AsyncMock(), McpToolOrigin(connection, identity, "write"))


@pytest.mark.parametrize("change", ["endpoint", "generation", "prefix", "unreviewed"])
async def test_an_mcp_call_from_another_account_than_reviewed_is_refused(change: str):
    """The run reaches only the identity its admission recorded: a call naming a
    different endpoint, authorization or prefix - or no recorded identity - stops."""
    from dataclasses import replace

    from app.agents.mcp import McpSourceIdentity, McpToolOrigin
    from app.core.exceptions import AuthorizationError
    from app.services.routine_authority import RoutineAuthority

    connection = uuid4()
    reviewed = McpSourceIdentity(
        endpoint_hash="a" * 64, authorization_generation=uuid4(), tool_prefix="source"
    )
    called = {
        "endpoint": replace(reviewed, endpoint_hash="b" * 64),
        "generation": replace(reviewed, authorization_generation=uuid4()),
        "prefix": replace(reviewed, tool_prefix="other"),
        "unreviewed": reviewed,
    }[change]
    authority = RoutineAuthority(
        routine_id=uuid4(),
        organization_id=uuid4(),
        user_id=uuid4(),
        root_agent_id=uuid4(),
        role="owner",
        acts_as_creator=False,
        mcp_sources={} if change == "unreviewed" else {connection: reviewed},
    )
    with pytest.raises(AuthorizationError):
        await authority._mcp_in(AsyncMock(), McpToolOrigin(connection, called, "write"))


async def test_watch_authority_does_not_apply_a_trigger_project_binding():
    from app.services.routine_authority import RoutineAuthority

    authority = RoutineAuthority(
        routine_id=uuid4(),
        organization_id=uuid4(),
        user_id=uuid4(),
        root_agent_id=uuid4(),
        role="owner",
        acts_as_creator=False,
        routine_kind="watch",
    )
    authority.require_project(None)
