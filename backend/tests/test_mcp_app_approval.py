"""A page approval binds one exact action, never a replay of its source run."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.core.permissions import OrgRoleName
from app.db.models.agent_run import AgentRun, ApprovalStatus, ToolApproval
from app.db.models.conversation import Message, ToolCall
from app.services import mcp_app_approval as module
from app.services.authz import Principal, PrincipalService
from app.services.authz.types import Credential, Execution

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def context() -> Principal:
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.ADMIN,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


@pytest.fixture
def call() -> ToolCall:
    return ToolCall(
        id=uuid4(), message_id=uuid4(), tool_call_id="call-1", tool_name="show_page", args={}
    )


@pytest.fixture
def approval(context: Principal, call: ToolCall) -> ToolApproval:
    return ToolApproval(
        id=uuid4(),
        organization_id=context.organization_id,
        run_id=uuid4(),
        agent_id=uuid4(),
        tool_id="send",
        tool_args={"to": "customer"},
        status=ApprovalStatus.APPROVED.value,
        created_at=datetime.now(UTC),
        decided_by_user_id=uuid4(),
        mcp_app_tool_call_id=call.id,
        mcp_app_requester_id=context.user_id,
    )


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession) -> None:
    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        yield mock_db_session

    monkeypatch.setattr(module, "get_db_context", session)
    monkeypatch.setattr(module, "record_audit", AsyncMock())


async def test_ungated_calls_do_not_create_an_approval(context: Principal, call: ToolCall) -> None:
    await module.authorize_app_action(
        context,
        call=call,
        agent_id=None,
        name="read",
        arguments={},
        required=False,
        approval_id=None,
    )
    module.record_audit.assert_not_awaited()


async def test_pending_action_is_recorded_before_the_refusal(
    monkeypatch: pytest.MonkeyPatch, context: Principal, call: ToolCall, approval: ToolApproval
) -> None:
    message = Message(
        id=call.message_id,
        conversation_id=uuid4(),
        run_id=approval.run_id,
        role="assistant",
        content="",
    )
    run = AgentRun(id=approval.run_id, agent_id=approval.agent_id)
    request = AsyncMock(return_value=approval)
    monkeypatch.setattr(
        module.conversation_repo, "get_message_by_id", AsyncMock(return_value=message)
    )
    monkeypatch.setattr(module.agent_run_repo, "get_run", AsyncMock(return_value=run))
    monkeypatch.setattr(module.ApprovalService, "request", request)
    with pytest.raises(ConflictError) as raised:
        await module.authorize_app_action(
            context,
            call=call,
            agent_id=None,
            name="send",
            arguments={"to": "customer"},
            required=True,
            approval_id=None,
        )
    assert raised.value.details["approval_id"] == str(approval.id)
    assert request.await_args.kwargs["mcp_app_tool_call_id"] == call.id
    assert request.await_args.kwargs["mcp_app_requester_id"] == context.user_id
    assert "customer" not in str(module.record_audit.await_args)


@pytest.mark.parametrize(
    "mismatch",
    ["source", "requester", "name", "arguments", "pending", "expired", "consumed", "decider"],
)
async def test_a_different_or_unusable_decision_never_dispatches(
    monkeypatch: pytest.MonkeyPatch,
    context: Principal,
    call: ToolCall,
    approval: ToolApproval,
    mismatch: str,
) -> None:
    if mismatch == "source":
        approval.mcp_app_tool_call_id = uuid4()
    if mismatch == "requester":
        approval.mcp_app_requester_id = uuid4()
    if mismatch == "name":
        approval.tool_id = "another"
    if mismatch == "arguments":
        approval.tool_args = {"to": "someone else"}
    if mismatch == "pending":
        approval.status = ApprovalStatus.PENDING.value
    if mismatch == "expired":
        approval.created_at -= module.APP_APPROVAL_LIFETIME + timedelta(seconds=1)
    if mismatch == "consumed":
        approval.mcp_app_consumed_at = datetime.now(UTC)
    monkeypatch.setattr(module.agent_run_repo, "get_approval", AsyncMock(return_value=approval))
    monkeypatch.setattr(
        PrincipalService,
        "for_continuation",
        AsyncMock(return_value=None if mismatch == "decider" else context),
    )
    consume = AsyncMock()
    monkeypatch.setattr(module.agent_run_repo, "consume_mcp_app_approval", consume)
    with pytest.raises((AuthorizationError, ConflictError)):
        await module.authorize_app_action(
            context,
            call=call,
            agent_id=None,
            name="send",
            arguments={"to": "customer"},
            required=False,
            approval_id=approval.id,
        )
    consume.assert_not_awaited()


async def test_an_approved_action_is_claimed_before_returning(
    monkeypatch: pytest.MonkeyPatch, context: Principal, call: ToolCall, approval: ToolApproval
) -> None:
    monkeypatch.setattr(module.agent_run_repo, "get_approval", AsyncMock(return_value=approval))
    monkeypatch.setattr(PrincipalService, "for_continuation", AsyncMock(return_value=context))
    consume = AsyncMock()
    monkeypatch.setattr(module.agent_run_repo, "consume_mcp_app_approval", consume)
    await module.authorize_app_action(
        context,
        call=call,
        agent_id=None,
        name="send",
        arguments={"to": "customer"},
        required=True,
        approval_id=approval.id,
    )
    consume.assert_awaited_once()
    assert consume.await_args.kwargs["approval"] is approval
    assert "customer" not in str(module.record_audit.await_args)


async def test_other_requesters_cannot_read_pending_action_status(
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncSession,
    context: Principal,
    call: ToolCall,
    approval: ToolApproval,
) -> None:
    approval.mcp_app_requester_id = uuid4()
    monkeypatch.setattr(module.agent_run_repo, "get_approval", AsyncMock(return_value=approval))
    with pytest.raises(NotFoundError):
        await module.approval_status(
            mock_db_session, context, call_id=call.id, approval_id=approval.id
        )


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
async def test_nonfinite_nested_arguments_are_refused_before_any_approval(
    context: Principal, call: ToolCall, value: float
) -> None:
    with pytest.raises(BadRequestError):
        await module.authorize_app_action(
            context,
            call=call,
            agent_id=None,
            name="send",
            arguments={"nested": [value]},
            required=True,
            approval_id=None,
        )
    module.record_audit.assert_not_awaited()


async def test_a_guest_cannot_request_a_page_approval(context: Principal, call: ToolCall) -> None:
    guest = Principal(
        user_id=None,
        organization_id=context.organization_id,
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    with pytest.raises(AuthorizationError):
        await module.authorize_app_action(
            guest,
            call=call,
            agent_id=None,
            name="send",
            arguments={},
            required=True,
            approval_id=None,
        )


@pytest.mark.parametrize("exists", [False, True])
async def test_a_page_without_a_source_run_cannot_ask_for_an_approval(
    monkeypatch: pytest.MonkeyPatch, context: Principal, call: ToolCall, exists: bool
) -> None:
    message = (
        Message(id=call.message_id, conversation_id=uuid4(), role="assistant", content="")
        if exists
        else None
    )
    monkeypatch.setattr(
        module.conversation_repo, "get_message_by_id", AsyncMock(return_value=message)
    )
    with pytest.raises(AuthorizationError):
        await module.authorize_app_action(
            context,
            call=call,
            agent_id=None,
            name="send",
            arguments={},
            required=True,
            approval_id=None,
        )


@pytest.mark.parametrize(
    "state", ["missing", "other_call", "expired", "pending", "no_decider", "guest"]
)
async def test_status_reveals_only_its_own_decision(
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncSession,
    context: Principal,
    call: ToolCall,
    approval: ToolApproval,
    state: str,
) -> None:
    if state == "other_call":
        approval.mcp_app_tool_call_id = uuid4()
    if state == "expired":
        approval.created_at -= module.APP_APPROVAL_LIFETIME + timedelta(seconds=1)
    if state == "guest":
        context = Principal(
            user_id=None,
            organization_id=context.organization_id,
            active_member_role=OrgRoleName.MEMBER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        approval.mcp_app_requester_id = None
    monkeypatch.setattr(
        module.agent_run_repo,
        "get_approval",
        AsyncMock(return_value=None if state == "missing" else approval),
    )
    monkeypatch.setattr(
        PrincipalService,
        "for_continuation",
        AsyncMock(return_value=None if state == "no_decider" else context),
    )
    if state in ["missing", "other_call"]:
        with pytest.raises(NotFoundError):
            await module.approval_status(
                mock_db_session, context, call_id=call.id, approval_id=approval.id
            )
    else:
        result = await module.approval_status(
            mock_db_session, context, call_id=call.id, approval_id=approval.id
        )
        assert result.status == ("expired" if state == "expired" else approval.status)
        assert result.can_decide is (state not in ["no_decider", "guest"])


@pytest.mark.parametrize(
    "cause", ["missing", "no_source_run", "no_decider", "demoted", "json_types"]
)
async def test_additional_approval_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    context: Principal,
    call: ToolCall,
    approval: ToolApproval,
    cause: str,
) -> None:
    if cause == "no_decider":
        approval.decided_by_user_id = None
    if cause == "json_types":
        approval.tool_args = {"to": True}
    monkeypatch.setattr(
        module.agent_run_repo,
        "get_approval",
        AsyncMock(return_value=None if cause == "missing" else approval),
    )
    monkeypatch.setattr(
        PrincipalService,
        "for_continuation",
        AsyncMock(
            return_value=Principal(
                user_id=context.user_id,
                organization_id=context.organization_id,
                active_member_role=OrgRoleName.MEMBER,
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            )
        ),
    )
    if cause == "no_source_run":
        message = Message(
            id=call.message_id,
            conversation_id=uuid4(),
            run_id=uuid4(),
            role="assistant",
            content="",
        )
        monkeypatch.setattr(
            module.conversation_repo, "get_message_by_id", AsyncMock(return_value=message)
        )
        monkeypatch.setattr(module.agent_run_repo, "get_run", AsyncMock(return_value=None))
    with pytest.raises(AuthorizationError):
        await module.authorize_app_action(
            context,
            call=call,
            agent_id=None,
            name="send",
            arguments={"to": 1} if cause == "json_types" else {"to": "customer"},
            required=True,
            approval_id=None if cause == "no_source_run" else approval.id,
        )


async def test_page_decisions_cannot_expire_or_wake_the_source_run(
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncSession,
    context: Principal,
    approval: ToolApproval,
) -> None:
    from app.services import approvals as lifecycle

    approval.status = ApprovalStatus.PENDING.value
    approval.created_at -= module.APP_APPROVAL_LIFETIME + timedelta(seconds=1)
    monkeypatch.setattr(
        module.agent_run_repo, "list_stale_approvals", AsyncMock(return_value=[approval])
    )
    monkeypatch.setattr(module.agent_run_repo, "get_approval", AsyncMock(return_value=approval))
    claim = AsyncMock()
    monkeypatch.setattr(module.agent_run_repo, "claim_parked_run", claim)
    monkeypatch.setattr(module.agent_run_repo, "decide_approval", AsyncMock(return_value=approval))
    settle = AsyncMock()
    monkeypatch.setattr(lifecycle.ApprovalService, "_settle_expired_run", settle)
    monkeypatch.setattr(lifecycle, "record_audit", AsyncMock())
    assert await lifecycle.ApprovalService(mock_db_session).expire_stale() == 1
    claim.assert_not_awaited()
    settle.assert_not_awaited()


async def test_expired_page_decisions_are_refused_before_the_queue_sweep(
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncSession,
    context: Principal,
    approval: ToolApproval,
) -> None:
    from app.core.exceptions import BadRequestError
    from app.services.approvals import ApprovalService

    approval.status = ApprovalStatus.PENDING.value
    approval.created_at -= module.APP_APPROVAL_LIFETIME + timedelta(seconds=1)
    monkeypatch.setattr(module.agent_run_repo, "get_approval", AsyncMock(return_value=approval))
    get_run = AsyncMock()
    monkeypatch.setattr(module.agent_run_repo, "get_run", get_run)
    with pytest.raises(BadRequestError, match="expired"):
        await ApprovalService(mock_db_session).decide(context, approval.id, approved=True)
    get_run.assert_not_awaited()


async def test_a_page_action_cannot_be_remembered_as_agent_consent(
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncSession,
    context: Principal,
    approval: ToolApproval,
) -> None:
    from app.core.exceptions import BadRequestError
    from app.services.approvals import ApprovalService

    approval.status = ApprovalStatus.PENDING.value
    approval.always_asks = False
    approval.platform_call = False
    monkeypatch.setattr(module.agent_run_repo, "get_approval", AsyncMock(return_value=approval))
    monkeypatch.setattr(module.agent_run_repo, "get_run", AsyncMock(return_value=None))
    with pytest.raises(BadRequestError, match="separately"):
        await ApprovalService(mock_db_session).decide(
            context, approval.id, approved=True, remember_scope="agent"
        )
