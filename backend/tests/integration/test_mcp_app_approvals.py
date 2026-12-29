"""Page decisions are one-use and do not join the original run's lifecycle."""

import asyncio
import importlib.util
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.exceptions import ConflictError
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, ApprovalStatus, RunStatus, ToolApproval
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import agent_run_repo
from app.services import mcp_app_approval as module
from app.services.approvals import ApprovalService
from app.services.authz import PrincipalService
from app.services.authz.types import Credential, Execution, Principal

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _seed(db: AsyncSession) -> tuple[Principal, ToolCall, ToolApproval]:
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.com", hashed_password="x")
    db.add(user)
    await db.flush()
    org = Organization(id=uuid4(), name="App actions", slug=uuid4().hex, created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    agent = Agent(
        id=uuid4(),
        organization_id=org.id,
        name="Charts",
        slug="charts-" + uuid4().hex[:8],
        created_by_user_id=user.id,
    )
    conversation = Conversation(id=uuid4(), organization_id=org.id, user_id=user.id)
    db.add_all([agent, conversation])
    await db.flush()
    run = AgentRun(
        id=uuid4(),
        organization_id=org.id,
        agent_id=agent.id,
        user_id=user.id,
        conversation_id=conversation.id,
        status=RunStatus.COMPLETED.value,
    )
    db.add(run)
    await db.flush()
    message = Message(
        id=uuid4(),
        conversation_id=conversation.id,
        run_id=run.id,
        role="assistant",
        content="Chart",
    )
    db.add(message)
    await db.flush()
    call = ToolCall(
        id=uuid4(),
        message_id=message.id,
        tool_call_id="call-1",
        tool_name="chart",
        args={},
        started_at=datetime.now(UTC),
        completed_at=datetime.now(UTC),
        status="completed",
    )
    db.add(call)
    await db.flush()
    approval = ToolApproval(
        id=uuid4(),
        organization_id=org.id,
        run_id=run.id,
        agent_id=agent.id,
        tool_id="send",
        tool_args={"to": "customer"},
        mcp_app_tool_call_id=call.id,
        mcp_app_requester_id=user.id,
        status=ApprovalStatus.APPROVED.value,
        decided_by_user_id=user.id,
        decided_at=datetime.now(UTC),
    )
    db.add(approval)
    await db.commit()
    return (
        Principal(
            user_id=user.id,
            organization_id=org.id,
            active_member_role=OrgRoleName.ADMIN,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        call,
        approval,
    )


async def test_two_requests_can_claim_an_approved_action_only_once(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, call, approval = await _seed(db)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def transaction() -> AsyncIterator[AsyncSession]:
        async with sessions() as session, session.begin():
            yield session

    monkeypatch.setattr(module, "get_db_context", transaction)
    monkeypatch.setattr(PrincipalService, "for_continuation", AsyncMock(return_value=ctx))

    async def claim() -> str:
        try:
            await module.authorize_app_action(
                ctx,
                call=call,
                agent_id=None,
                name="send",
                arguments={"to": "customer"},
                required=True,
                approval_id=approval.id,
            )
        except ConflictError:
            return "already consumed"
        return "dispatch permitted"

    assert sorted(await asyncio.gather(claim(), claim())) == [
        "already consumed",
        "dispatch permitted",
    ]
    async with sessions() as check:
        row = await check.get(ToolApproval, approval.id)
        assert row is not None and row.mcp_app_consumed_at is not None


async def test_page_decision_does_not_resume_or_settle_the_source_run(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, approval = await _seed(db)
    approval.status = ApprovalStatus.PENDING.value
    approval.decided_by_user_id = None
    approval.decided_at = None
    run = await db.get(AgentRun, approval.run_id)
    assert run is not None
    run.status = RunStatus.AWAITING_APPROVAL.value
    original = await agent_run_repo.create_approval(
        db,
        approval_id=uuid4(),
        organization_id=ctx.organization_id,
        run_id=run.id,
        agent_id=run.agent_id,
        tool_id="original",
        tool_args={},
    )
    await db.flush()
    wake = AsyncMock()
    monkeypatch.setattr("app.services.approvals.spawn_after_commit", wake)
    await ApprovalService(db).decide(ctx, approval.id, approved=True)
    assert run.status == RunStatus.AWAITING_APPROVAL.value
    assert original.status == ApprovalStatus.PENDING.value
    assert [
        row.id
        for row in await agent_run_repo.list_approvals_for_run(
            db, run_id=run.id, organization_id=ctx.organization_id
        )
    ] == [original.id]
    wake.assert_not_called()
    rows = await db.execute(select(ToolApproval).where(ToolApproval.run_id == run.id))
    assert len(rows.scalars().all()) == 2


async def test_pending_page_action_is_committed_before_the_request_waits_for_approval(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, call, previous = await _seed(db)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def transaction() -> AsyncIterator[AsyncSession]:
        async with sessions() as session, session.begin():
            yield session

    monkeypatch.setattr(module, "get_db_context", transaction)
    with pytest.raises(ConflictError) as raised:
        await module.authorize_app_action(
            ctx,
            call=call,
            agent_id=str(previous.agent_id),
            name="send",
            arguments={"to": "another customer"},
            required=True,
            approval_id=None,
            account="Work mailbox",
        )
    pending_id = raised.value.details["approval_id"]
    async with sessions() as check:
        row = await check.get(ToolApproval, UUID(pending_id))
        assert row is not None and row.status == ApprovalStatus.PENDING.value
        assert row.mcp_app_tool_call_id == call.id
        assert row.mcp_app_requester_id == ctx.user_id
        assert row.account == "Work mailbox"
        approvals, count = await ApprovalService(check).list_approvals(ctx)
        assert count == 1 and approvals[0].mcp_app_tool_call_id == call.id
        assert approvals[0].triggered_by_user_id == ctx.user_id


@pytest.mark.parametrize("history", ["page", "long_name"])
async def test_downgrade_cannot_reinterpret_page_history_as_agent_approval(
    db: AsyncSession, history: str
) -> None:
    _, _, approval = await _seed(db)
    if history == "long_name":
        approval.mcp_app_tool_call_id = None
        approval.tool_id = "x" * 65
        await db.commit()
    path = Path(__file__).parents[2] / "alembic/versions/0392_mcp_app_approvals.py"
    spec = importlib.util.spec_from_file_location("page_approval_migration", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def downgrade(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

    connection = await db.connection()
    with pytest.raises(RuntimeError):
        await connection.run_sync(downgrade)
    await db.refresh(approval)
    assert approval.tool_id == ("x" * 65 if history == "long_name" else "send")


async def test_a_deleted_page_requester_is_not_replaced_with_the_source_run_owner(
    db: AsyncSession,
) -> None:
    ctx, _, approval = await _seed(db)
    approval.status = ApprovalStatus.PENDING.value
    approval.mcp_app_requester_id = None
    await db.flush()
    rows, count = await ApprovalService(db).list_approvals(ctx)
    assert count == 1
    assert rows[0].triggered_by_user_id is None
    assert rows[0].triggered_by_email is None
    assert rows[0].asked_in_chat is None
    assert rows[0].continues_in_chat is False
