"""Handing an inactive member's items to someone else from their review, against a real database.

What a mock cannot show: that each kind changes hands through the service that owns it, that
the member keeps no grant on what was handed over, and that the review refuses a new owner who
is the member under review or who stopped acting here too.
"""

import pytest
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import ResourceGrant, Visibility
from app.db.models.skill import Skill
from app.db.models.workflow import Workflow
from app.schemas.housekeeping import (
    EstateResourceType,
    HousekeepingWindDown,
    HousekeepingWindDownItem,
    HousekeepingWindDownResult,
)
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago
from tests.integration.test_housekeeping_member_estate import (
    _base,
    _connection,
    _estate,
    _gone_quiet,
    _membership_id,
    _skill,
)

pytestmark = pytest.mark.anyio

type Target = Agent | AgentTrigger | Workflow | KnowledgeBase | Skill | McpConnection

_KINDS: dict[type, EstateResourceType] = {
    Agent: "agent",
    AgentTrigger: "routine",
    Workflow: "workflow",
    KnowledgeBase: "knowledge_base",
    Skill: "skill",
    McpConnection: "mcp_connection",
}


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _hand_over(
    db: AsyncSession, tenant: Tenant, member: AuthContext, rows: list[Target], to: AuthContext
) -> HousekeepingWindDownResult:
    await HousekeepingService(db).compute(tenant.org.id, now=NOW)
    data = HousekeepingWindDown(
        items=[
            HousekeepingWindDownItem(
                resource_type=_KINDS[type(row)],
                resource_id=row.id,
                action="transfer",
                to_user_id=to.user_id,
            )
            for row in rows
        ]
    )
    return await HousekeepingService(db).wind_down(
        tenant.owner, await _membership_id(db, member), data
    )


async def _grants_to(db: AsyncSession, person: AuthContext) -> list[ResourceGrant]:
    return list(
        (
            await db.scalars(
                select(ResourceGrant).where(ResourceGrant.subject_user_id == person.user_id)
            )
        ).all()
    )


class TestHandOver:
    async def test_each_kind_changes_hands_and_the_member_keeps_no_grant(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        heir = await tenant.person("builder")
        agent = await tenant.agent(owner=member)
        routine = await tenant.routine(agent, creator=member, is_active=True)
        workflow = await tenant.workflow()
        workflow.owner_user_id = member.user_id
        base = await _base(tenant, member)
        skill = await _skill(db, member)
        await db.flush()

        result = await _hand_over(db, tenant, member, [agent, routine, workflow, base, skill], heir)

        assert [(outcome.done, outcome.message) for outcome in result.outcomes] == [
            (True, None)
        ] * 5
        for row in (agent, workflow, base, skill):
            await db.refresh(row)
            assert row.owner_user_id == heir.user_id
        await db.refresh(routine)
        assert routine.created_by_user_id == heir.user_id
        assert await _grants_to(db, member) == []
        step = (
            await db.scalars(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.organization_id == tenant.org.id,
                    AppAdminAuditLog.action == "housekeeping.member_wound_down",
                )
            )
        ).one()
        assert step.details is not None
        assert (step.details["done"], step.details["actions"]) == (5, ["transfer"])

    async def test_a_private_agent_changes_hands_before_the_routine_that_runs_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        """The heir can run the agent only once it is theirs, whatever order it was picked in."""
        member = await _gone_quiet(db, tenant)
        heir = await tenant.person("member")
        agent = await tenant.agent(owner=member)
        agent.visibility = Visibility.PRIVATE.value
        routine = await tenant.routine(agent, creator=member)
        await db.flush()

        result = await _hand_over(db, tenant, member, [routine, agent], heir)

        assert [(outcome.done, outcome.message) for outcome in result.outcomes] == [
            (True, None)
        ] * 2
        await db.refresh(routine)
        assert routine.created_by_user_id == heir.user_id

    async def test_a_grant_the_member_held_on_their_own_item_goes_with_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        heir = await tenant.person("builder")
        agent = await tenant.agent(owner=member)
        db.add(
            ResourceGrant(
                organization_id=tenant.org.id,
                subject_user_id=member.user_id,
                resource_type="agent",
                resource_id=agent.id,
                level="edit",
            )
        )
        await db.flush()

        result = await _hand_over(db, tenant, member, [agent], heir)

        assert result.outcomes[0].done is True
        assert await _grants_to(db, member) == []

    async def test_the_review_offers_a_hand_over_and_names_who_cannot_receive_one(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        also_quiet = await _gone_quiet(db, tenant)
        agent = await tenant.agent(owner=member)
        paused = await tenant.routine(agent, creator=member)
        connection = await _connection(tenant, member)

        estate = await _estate(db, tenant, member)

        offered = {item.resource_id: item.actions for item in estate.items}
        addressed = {item.resource_id: item.agent_id for item in estate.items}
        assert (addressed[paused.id], addressed[agent.id]) == (agent.id, None)
        assert offered[agent.id] == ["archive", "transfer"]
        assert offered[paused.id] == ["archive", "transfer"]
        assert offered[connection.id] == ["archive"]
        assert set(estate.inactive_user_ids) == {member.user_id, also_quiet.user_id}


@pytest.mark.security
class TestRefusedRecipients:
    async def test_the_member_under_review_cannot_receive_their_own_item(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        agent = await tenant.agent(owner=member)

        result = await _hand_over(db, tenant, member, [agent], member)

        assert result.outcomes[0].done is False
        assert result.outcomes[0].message == "The new owner can't be the member under review"

    async def test_a_member_who_stopped_acting_too_cannot_receive_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        also_quiet = await _gone_quiet(db, tenant)
        agent = await tenant.agent(owner=member)

        result = await _hand_over(db, tenant, member, [agent], also_quiet)

        assert result.outcomes[0].message == "The new owner has stopped acting here too"
        await db.refresh(agent)
        assert agent.owner_user_id == member.user_id

    async def test_a_member_who_joined_long_ago_but_acts_now_can(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        veteran = await tenant.person("builder")
        await db.execute(
            update(OrganizationMember)
            .where(OrganizationMember.user_id == veteran.user_id)
            .values(joined_at=_days_ago(400), last_active_at=_days_ago(1))
        )
        skill = await _skill(db, member)

        result = await _hand_over(db, tenant, member, [skill], veteran)

        assert result.outcomes[0].done is True

    async def test_a_kind_that_never_changes_hands_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        connection = await _connection(tenant, member)

        result = await _hand_over(db, tenant, member, [connection], tenant.owner)

        assert result.outcomes[0].message == "This item cannot change hands from a review"

    async def test_the_services_own_refusal_of_a_recipient_is_reported(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        viewer = await tenant.person("viewer")
        agent = await tenant.agent(owner=member)

        result = await _hand_over(db, tenant, member, [agent], viewer)

        assert result.outcomes[0].done is False
        assert result.outcomes[0].message == "Their role can't manage this kind of thing."


def test_a_recipient_goes_with_a_transfer_and_only_with_one() -> None:
    with pytest.raises(ValidationError):
        HousekeepingWindDownItem.model_validate(
            {"resource_type": "agent", "resource_id": NOW.isoformat(), "action": "transfer"}
        )
    with pytest.raises(ValidationError, match="only of one"):
        HousekeepingWindDownItem.model_validate(
            {
                "resource_type": "agent",
                "resource_id": "00000000-0000-0000-0000-000000000001",
                "action": "archive",
                "to_user_id": "00000000-0000-0000-0000-000000000002",
            }
        )
