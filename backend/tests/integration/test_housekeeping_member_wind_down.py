"""Winding down an inactive member's items, against a real database.

What a mock cannot show: that each item goes through the service that owns it and comes
back the same way, that an item which is not the member's is refused while the rest are
done, that one service's refusal leaves the others in place, and that History counts what
was done against the review.
"""

import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentStatus
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import OrganizationMember
from app.db.models.skill import Skill
from app.db.models.workflow import Workflow
from app.schemas.housekeeping import (
    HousekeepingWindDown,
    HousekeepingWindDownItem,
    HousekeepingWindDownResult,
)
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago
from tests.integration.test_housekeeping_member_estate import (
    _base,
    _connection,
    _gone_quiet,
    _key,
    _membership_id,
    _skill,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


type Target = Agent | AgentTrigger | Workflow | KnowledgeBase | Skill | McpConnection | ApiKey

_KINDS: dict[type, str] = {
    Agent: "agent",
    AgentTrigger: "routine",
    Workflow: "workflow",
    KnowledgeBase: "knowledge_base",
    Skill: "skill",
    McpConnection: "mcp_connection",
    ApiKey: "api_key",
}


async def _wind_down(
    db: AsyncSession,
    tenant: Tenant,
    member: AuthContext,
    steps: list[tuple[Target, str]],
    *,
    caller: AuthContext | None = None,
    compute: bool = True,
) -> HousekeepingWindDownResult:
    if compute:
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
    data = HousekeepingWindDown(
        items=[
            HousekeepingWindDownItem.model_validate(
                {"resource_type": _KINDS[type(row)], "resource_id": row.id, "action": action}
            )
            for row, action in steps
        ]
    )
    return await HousekeepingService(db).wind_down(
        caller or tenant.owner, await _membership_id(db, member), data
    )


async def _quiet_connection(tenant: Tenant, member: AuthContext) -> McpConnection:
    """A switched-off connection, so restoring it reaches no server."""
    connection = await _connection(tenant, member)
    connection.is_enabled = False
    await tenant.db.flush()
    return connection


class TestEveryKind:
    async def test_each_item_winds_down_through_its_service_and_comes_back(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        agent = await tenant.agent(owner=member)
        agent.draft_spec = AgentSpec(name="Support").model_dump(mode="json")
        running = await tenant.routine(agent, creator=member, is_active=True)
        retired = await tenant.routine(agent, creator=member)
        workflow = await tenant.workflow()
        workflow.owner_user_id = member.user_id
        base = await _base(tenant, member)
        skill = await _skill(db, member)
        connection = await _quiet_connection(tenant, member)
        key = await _key(tenant, member)

        result = await _wind_down(
            db,
            tenant,
            member,
            [
                (agent, "archive"),
                (running, "pause"),
                (retired, "archive"),
                (workflow, "archive"),
                (base, "archive"),
                (skill, "archive"),
                (connection, "archive"),
                (key, "revoke"),
            ],
        )

        assert [(outcome.done, outcome.message) for outcome in result.outcomes] == [
            (True, None)
        ] * 8
        for row in (agent, running, retired, workflow, base, skill, connection, key):
            await db.refresh(row)
        assert agent.status == AgentStatus.ARCHIVED.value
        assert running.is_active is False
        assert None not in (
            retired.archived_at,
            workflow.archived_at,
            base.archived_at,
            skill.archived_at,
            connection.archived_at,
            key.revoked_at,
        )

        undone = await _wind_down(
            db,
            tenant,
            member,
            [
                (agent, "unarchive"),
                (running, "resume"),
                (retired, "unarchive"),
                (workflow, "unarchive"),
                (base, "unarchive"),
                (skill, "unarchive"),
                (connection, "unarchive"),
            ],
            compute=False,
        )

        # Resuming runs the routine service's own check that its sources were reviewed.
        assert [(o.done, o.message) for o in undone.outcomes] == [
            (True, None),
            (False, "Review this routine's sources before running it again"),
            *[(True, None)] * 5,
        ]
        for row in (agent, running, retired, workflow, base, skill, connection):
            await db.refresh(row)
        assert agent.status != AgentStatus.ARCHIVED.value
        assert running.is_active is False
        assert {
            retired.archived_at,
            workflow.archived_at,
            base.archived_at,
            skill.archived_at,
            connection.archived_at,
        } == {None}


@pytest.mark.security
class TestRefusals:
    async def test_an_item_that_is_not_the_members_is_refused_and_the_rest_done(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        colleague = await tenant.person("builder")
        theirs = await tenant.agent(owner=member)
        colleagues = await tenant.agent(owner=colleague)
        personal = await _base(tenant, member, scope="personal")
        own_connection = McpConnection(
            scope="user",
            user_id=member.user_id,
            created_by_user_id=member.user_id,
            name=f"conn-{uuid.uuid4().hex[:8]}",
            url="https://mcp.example.com/sse",
            secret_key_version=1,
        )
        db.add(own_connection)
        elsewhere = await Tenant(db).setup()
        foreign = await elsewhere.agent()
        missing = Agent(id=uuid.uuid4())

        result = await _wind_down(
            db,
            tenant,
            member,
            [
                (colleagues, "archive"),
                (personal, "archive"),
                (own_connection, "archive"),
                (foreign, "archive"),
                (missing, "archive"),
                (theirs, "archive"),
            ],
        )

        assert [outcome.done for outcome in result.outcomes] == [False] * 5 + [True]
        assert result.outcomes[0].message == (
            "This is not one of the member's items in the organization"
        )
        for row in (colleagues, foreign):
            await db.refresh(row)
            assert row.status != AgentStatus.ARCHIVED.value
        for kept in (personal, own_connection):
            await db.refresh(kept)
            assert kept.archived_at is None

    async def test_an_action_that_does_not_fit_the_item_is_refused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        agent = await tenant.agent(owner=member)
        key = await _key(tenant, member)

        result = await _wind_down(db, tenant, member, [(agent, "pause"), (key, "archive")])

        assert [outcome.message for outcome in result.outcomes] == [
            "This item cannot be paused from a review",
            "This item cannot be archived from a review",
        ]

    async def test_a_member_who_acted_again_keeps_their_items_but_undo_still_works(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        live = await tenant.agent(owner=member)
        archived = await tenant.agent(owner=member, status=AgentStatus.ARCHIVED, archived_days=1)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        await db.execute(
            update(OrganizationMember)
            .where(
                OrganizationMember.organization_id == member.organization_id,
                OrganizationMember.user_id == member.user_id,
            )
            .values(last_active_at=_days_ago(1))
        )

        result = await _wind_down(
            db, tenant, member, [(live, "archive"), (archived, "unarchive")], compute=False
        )

        assert [(outcome.done, outcome.message) for outcome in result.outcomes] == [
            (False, "The member has acted here again since the review opened"),
            (True, None),
        ]
        await db.refresh(live)
        assert live.status != AgentStatus.ARCHIVED.value

    async def test_a_service_refusal_is_reported_and_the_others_stay_done(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        default = await _base(tenant, member)
        default.is_default = True
        other = await _base(tenant, member)
        await db.flush()

        result = await _wind_down(db, tenant, member, [(default, "archive"), (other, "archive")])

        assert [(outcome.done, outcome.message) for outcome in result.outcomes] == [
            (False, "Cannot archive the default knowledge base"),
            (True, None),
        ]
        await db.refresh(other)
        assert other.archived_at is not None


class TestHistory:
    async def test_what_was_done_counts_against_the_review_and_one_entry_records_the_step(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        agent = await tenant.agent(owner=member)
        colleagues = await tenant.agent(owner=await tenant.person("builder"))

        await _wind_down(db, tenant, member, [(agent, "archive"), (colleagues, "archive")])

        entries = (
            await db.scalars(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.organization_id == tenant.org.id,
                    AppAdminAuditLog.action.in_(
                        ["agent.archived", "housekeeping.member_wound_down"]
                    ),
                )
            )
        ).all()
        by_action = {entry.action: entry.details for entry in entries}
        assert by_action["agent.archived"]["housekeeping"]["rule"] == "member_inactive"
        step = by_action["housekeeping.member_wound_down"]
        assert (step["done"], step["refused"], step["actions"]) == (1, 1, ["archive"])

        listed = await HousekeepingService(db).history(tenant.owner)
        kinds = {(item.kind, item.resource_id) for item in listed.items}
        assert ("archived", agent.id) in kinds
        assert ("wound_down", await _membership_id(db, member)) in kinds


@pytest.mark.security
class TestWhoMayDoIt:
    async def test_somebody_who_may_not_manage_members_is_told_it_does_not_exist(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        builder = await tenant.person("builder")
        agent = await tenant.agent(owner=member)

        with pytest.raises(NotFoundError):
            await _wind_down(db, tenant, member, [(agent, "archive")], caller=builder)
        await db.refresh(agent)
        assert agent.status != AgentStatus.ARCHIVED.value

    async def test_an_active_member_has_nothing_to_wind_down(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        active = await tenant.person("builder")
        agent = await tenant.agent(owner=active)

        with pytest.raises(NotFoundError):
            await _wind_down(db, tenant, active, [(agent, "archive")])
