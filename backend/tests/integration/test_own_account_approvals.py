"""A member answers a call through their own MCP account, and nobody else's (#4545)."""

import uuid
from dataclasses import replace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, BadRequestError
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent
from app.db.models.agent_run import ApprovalStatus, ToolApproval
from app.db.models.organization import Organization
from app.repositories import agent_presence as agent_presence_repo
from app.schemas.organization import OrganizationUpdate
from app.services.approvals import ApprovalService
from app.services.authz.types import Principal
from app.services.organization import OrganizationService
from tests.integration.test_platform_approval_owner import (
    _impersonated_by,
    _member,
    _org,
    _parked,
    _parked_runs,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _own_call(
    db: AsyncSession,
    org: Organization,
    person: Principal,
    *,
    status: ApprovalStatus = ApprovalStatus.PENDING,
) -> ToolApproval:
    """`person`'s run, parked on a call written through the service that raises one."""
    run, parked = await _parked(db, org, person, tool_id="jira_create_issue", always_asks=False)
    agent = await db.get_one(Agent, run.agent_id)
    agent.visibility = "org"
    own = await ApprovalService(db).request(
        approval_id=uuid.uuid4(),
        organization_id=org.id,
        run_id=run.id,
        agent_id=run.agent_id,
        tool_id="jira_create_issue",
        tool_args={"summary": "Printer"},
        own_account=True,
    )
    state = dict(run.paused_state or {})
    state["tool_call_ids"] = {str(own.id): state["tool_call_ids"][str(parked.id)]}
    run.paused_state = state
    await db.delete(parked)
    own.status = status.value
    await db.flush()
    return own


@pytest.mark.parametrize("approved", [True, False])
async def test_a_member_answers_their_own_accounts_call(db: AsyncSession, approved: bool) -> None:
    org = await _org(db)
    member = await _member(db, org, OrgRoleName.MEMBER)
    own = await _own_call(db, org, member)

    decided = await ApprovalService(db).decide(member, own.id, approved=approved)

    assert decided.status == (ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED)
    assert decided.decided_by_user_id == member.user_id


async def test_another_member_neither_reads_nor_answers_it(db: AsyncSession) -> None:
    org = await _org(db)
    member = await _member(db, org, OrgRoleName.MEMBER)
    colleague = await _member(db, org, OrgRoleName.MEMBER)
    own = await _own_call(db, org, member)
    service = ApprovalService(db)

    assert await service.list_approvals(colleague) == ([], 0)
    with pytest.raises(AuthorizationError):
        await service.decide(colleague, own.id, approved=True)
    impersonator = uuid.uuid4()
    with _impersonated_by(impersonator), pytest.raises(AuthorizationError):
        await service.decide(replace(member, impersonator_id=impersonator), own.id, approved=True)


async def test_the_member_finds_it_in_their_queue_and_an_approver_still_answers_it(
    db: AsyncSession,
) -> None:
    org = await _org(db)
    member = await _member(db, org, OrgRoleName.MEMBER)
    operator = await _member(db, org, OrgRoleName.OPERATOR)
    own = await _own_call(db, org, member)
    service = ApprovalService(db)

    rows, _total = await service.list_approvals(member)
    kinds = await agent_presence_repo.pending_call_kinds(
        db, organization_id=org.id, run_ids=[own.run_id]
    )

    assert [(row.id, row.may_approve) for row in rows] == [(own.id, True)]
    assert [kind.person_may_answer for kind in kinds] == [True]
    decided = await service.decide(operator, own.id, approved=True)
    assert decided.decided_by_user_id == operator.user_id


async def test_the_member_continues_their_run_past_it(db: AsyncSession) -> None:
    """Past the permission check: the next refusal is the spec the fixture never published."""
    org = await _org(db)
    member = await _member(db, org, OrgRoleName.MEMBER)
    own = await _own_call(db, org, member, status=ApprovalStatus.APPROVED)

    with pytest.raises(BadRequestError, match="no longer exists"):
        await _parked_runs(db).resume(member, own.run_id)


async def test_an_organization_that_turns_it_off_keeps_every_call_for_its_approvers(
    db: AsyncSession,
) -> None:
    org = await _org(db)
    admin = await _member(db, org, OrgRoleName.ADMIN)
    member = await _member(db, org, OrgRoleName.MEMBER)
    waiting = await _own_call(db, org, member)
    assert admin.user_id is not None

    await OrganizationService(db).update(
        org.id, OrganizationUpdate(members_approve_own_accounts=False), requester_id=admin.user_id
    )
    raised_later = await _own_call(db, org, member)
    # Parked by a transaction that read the setting before it was turned off.
    raced = await _own_call(db, org, member)
    raced.person_may_answer = True
    await db.flush()
    await db.refresh(waiting)

    assert not waiting.person_may_answer and not raised_later.person_may_answer
    for call in (waiting, raised_later, raced):
        with pytest.raises(AuthorizationError):
            await ApprovalService(db).decide(member, call.id, approved=True)
