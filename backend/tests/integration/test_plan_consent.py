"""One approved plan stands in for its listed calls, in its own run only (#3904).

Against the real database, because what bounds the consent is the query: the
run, the person who clicked, a click rather than a standing consent, and the
calls already recorded under the plan.
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent
from app.db.models.agent_run import (
    AgentRun,
    ApprovalDecidedVia,
    ApprovalStatus,
    RunStatus,
    RunSurface,
    ToolApproval,
)
from app.db.models.conversation import Conversation
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import agent_run_repo
from app.services.approvals import ApprovalService
from app.services.authz.types import Principal, Execution, Credential

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ARGS = {"agent_id": "00000000-0000-4000-8000-0000000000e1", "prompt": "Vendor digest"}
PLAN = {
    "plan": {
        "title": "Vendor review",
        "steps": [
            {
                "kind": "routine",
                "name": "Monday digest",
                "operation": "new",
                "tool": "create_routine",
                "arguments": ARGS,
            }
        ],
    }
}


async def _person(db: AsyncSession, org: Organization) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    db.add(
        OrganizationMember(id=uuid.uuid4(), organization_id=org.id, user_id=user.id, role="member")
    )
    await db.flush()
    return user


async def _chat(db: AsyncSession):
    owner = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(owner)
    await db.flush()
    org = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(org)
    await db.flush()
    person = await _person(db, org)
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=org.id,
        slug=f"ops-{uuid.uuid4().hex[:8]}",
        name="Ops",
        draft_spec={},
    )
    db.add(agent)
    await db.flush()
    return org, person, agent


async def _run(db: AsyncSession, org: Organization, agent: Agent, person: User) -> AgentRun:
    chat = Conversation(id=uuid.uuid4(), organization_id=org.id, user_id=person.id)
    db.add(chat)
    await db.flush()
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=org.id,
        agent_id=agent.id,
        user_id=person.id,
        conversation_id=chat.id,
        status=RunStatus.RUNNING.value,
        surface=RunSurface.WEB.value,
        started_at=datetime.now(UTC),
    )
    db.add(run)
    await db.flush()
    return run


async def _plan(
    db: AsyncSession,
    run: AgentRun,
    person: User,
    *,
    via: str = "click",
    status: str = "approved",
    plan: dict | None = None,
) -> ToolApproval:
    row = ToolApproval(
        id=uuid.uuid4(),
        organization_id=run.organization_id,
        run_id=run.id,
        agent_id=run.agent_id,
        tool_id="agenticos_propose_plan",
        tool_args=PLAN if plan is None else plan,
        platform_call=True,
        always_asks=True,
        status=status,
        decided_by_user_id=person.id,
        decided_at=datetime.now(UTC),
        decided_via=via,
    )
    db.add(row)
    await db.flush()
    return row


async def _consent(db: AsyncSession, run: AgentRun, person: User, args: dict | None = None):
    ctx = Principal(
        user_id=person.id,
        organization_id=run.organization_id,
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    return await ApprovalService(db).plan_consent(
        ctx,
        run.id,
        tool="create_routine",
        tool_id="agenticos_create_routine",
        tool_args=dict(ARGS) if args is None else args,
        used_in_run=lambda _plan: 0,
    )


async def test_the_listed_call_runs_once_under_the_plan_in_its_own_run(db: AsyncSession) -> None:
    org, person, agent = await _chat(db)
    run = await _run(db, org, agent, person)
    plan = await _plan(db, run, person)

    grant = await _consent(db, run, person)
    assert grant is not None and grant.plan_approval_id == plan.id
    assert await _consent(db, run, person, {**ARGS, "prompt": "Other"}) is None

    await agent_run_repo.create_approval(
        db,
        approval_id=uuid.uuid4(),
        organization_id=org.id,
        run_id=run.id,
        agent_id=agent.id,
        tool_id="agenticos_create_routine",
        tool_args=dict(ARGS),
        standing_consent_by=person.id,
        plan_approval_id=plan.id,
        platform_call=True,
        always_asks=True,
    )
    assert await _consent(db, run, person) is None


async def test_another_run_another_member_or_an_unclicked_plan_covers_nothing(
    db: AsyncSession,
) -> None:
    org, person, agent = await _chat(db)
    run = await _run(db, org, agent, person)
    await _plan(db, run, person)

    later = await _run(db, org, agent, person)
    assert await _consent(db, later, person) is None

    colleague = await _person(db, org)
    theirs = await _run(db, org, agent, colleague)
    await _plan(db, theirs, person)
    assert await _consent(db, theirs, colleague) is None

    waived = await _run(db, org, agent, person)
    await _plan(db, waived, person, via=ApprovalDecidedVia.STANDING.value)
    assert await _consent(db, waived, person) is None

    rejected = await _run(db, org, agent, person)
    await _plan(db, rejected, person, status=ApprovalStatus.REJECTED.value)
    assert await _consent(db, rejected, person) is None


async def test_a_plan_row_must_name_its_plan(db: AsyncSession) -> None:
    org, person, agent = await _chat(db)
    run = await _run(db, org, agent, person)
    db.add(
        ToolApproval(
            id=uuid.uuid4(),
            organization_id=org.id,
            run_id=run.id,
            agent_id=agent.id,
            tool_id="agenticos_create_routine",
            tool_args={},
            status=ApprovalStatus.APPROVED.value,
            decided_by_user_id=person.id,
            decided_via=ApprovalDecidedVia.PLAN.value,
        )
    )
    with pytest.raises(IntegrityError):
        await db.flush()


async def test_a_plan_s_steps_are_granted_in_their_order(db: AsyncSession) -> None:
    # #3959 review: the second step called first asks again, so it cannot land
    # before the first fails and stops the plan.
    org, person, agent = await _chat(db)
    run = await _run(db, org, agent, person)
    later = {**ARGS, "prompt": "Weekly close"}
    first = PLAN["plan"]["steps"][0]
    plan = await _plan(
        db,
        run,
        person,
        plan={"plan": {"title": "Vendor review", "steps": [first, {**first, "arguments": later}]}},
    )

    assert await _consent(db, run, person, later) is None
    assert await _consent(db, run, person) is not None
    await agent_run_repo.create_approval(
        db,
        approval_id=uuid.uuid4(),
        organization_id=org.id,
        run_id=run.id,
        agent_id=agent.id,
        tool_id="agenticos_create_routine",
        tool_args=dict(ARGS),
        standing_consent_by=person.id,
        plan_approval_id=plan.id,
        platform_call=True,
        always_asks=True,
    )
    assert await _consent(db, run, person) is None
    granted = await _consent(db, run, person, later)
    assert granted is not None and granted.plan_approval_id == plan.id
