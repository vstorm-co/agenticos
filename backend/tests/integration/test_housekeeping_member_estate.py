"""An inactive member's estate, against a real database.

What a mock cannot show: that the review lists only what the member owns in this
organization and has not put away, that "others use it" is read from runs, searches and
bindings by somebody else inside the window and not from the member's own, and that only
somebody who may review the member, while a suggestion to is open, is shown any of it.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentStatus
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.api_key import ApiKey
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.knowledge_gap import KnowledgeSearch
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import OrganizationMember
from app.db.models.skill import Skill
from app.db.models.workflow_run import WorkflowRun
from app.repositories import agent_run_repo, member_repo
from app.schemas.housekeeping import HousekeepingMemberEstate
from app.services.housekeeping import HousekeepingService
from app.services.skills import SkillService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _gone_quiet(db: AsyncSession, tenant: Tenant, role: str = "builder") -> AuthContext:
    """A member last active 90 days ago, with the suggestion to review them open."""
    person = await tenant.person(role)
    await db.execute(
        update(OrganizationMember)
        .where(
            OrganizationMember.organization_id == person.organization_id,
            OrganizationMember.user_id == person.user_id,
        )
        .values(joined_at=_days_ago(400), last_active_at=_days_ago(90))
    )
    return person


async def _membership_id(db: AsyncSession, person: AuthContext) -> uuid.UUID:
    membership = await member_repo.get(
        db, organization_id=person.organization_id, user_id=person.user_id
    )
    assert membership is not None
    return membership.id


async def _estate(
    db: AsyncSession, tenant: Tenant, person: AuthContext, *, caller: AuthContext | None = None
) -> HousekeepingMemberEstate:
    await HousekeepingService(db).compute(tenant.org.id, now=NOW)
    return await HousekeepingService(db).member_estate(
        caller or tenant.owner, await _membership_id(db, person), now=NOW
    )


async def _base(tenant: Tenant, owner: AuthContext, *, scope: str = "org") -> KnowledgeBase:
    base = KnowledgeBase(
        name=f"Handbook {uuid.uuid4().hex[:6]}",
        scope=scope,
        collection_name=f"kb_{uuid.uuid4().hex[:8]}",
        embedding_model="m",
        embedding_dim=3,
        embedding_provider="openrouter",
        organization_id=tenant.org.id,
        owner_user_id=owner.user_id,
        visibility="org",
    )
    tenant.db.add(base)
    await tenant.db.flush()
    return base


async def _skill(db: AsyncSession, owner: AuthContext) -> Skill:
    return await SkillService(db).create(
        owner,
        name=f"skill-{uuid.uuid4().hex[:8]}",
        description="How refunds work",
        content="Refunds reach the original payment method.",
    )


async def _connection(tenant: Tenant, creator: AuthContext) -> McpConnection:
    connection = McpConnection(
        scope="org",
        organization_id=tenant.org.id,
        created_by_user_id=creator.user_id,
        name=f"conn-{uuid.uuid4().hex[:8]}",
        url="https://mcp.example.com/sse",
        secret_key_version=1,
    )
    tenant.db.add(connection)
    await tenant.db.flush()
    return connection


async def _key(tenant: Tenant, person: AuthContext, **fields: object) -> ApiKey:
    key = ApiKey(
        **(
            {
                "organization_id": tenant.org.id,
                "user_id": person.user_id,
                "name": "Reports export",
                "prefix": uuid.uuid4().hex[:12],
                "key_hash": uuid.uuid4().hex,
                "scopes": [],
            }
            | fields
        )
    )
    tenant.db.add(key)
    await tenant.db.flush()
    return key


async def _run(
    db: AsyncSession,
    tenant: Tenant,
    agent: Agent,
    by: AuthContext,
    *,
    days_ago: int = 5,
    is_test: bool = False,
) -> AgentRun:
    return await agent_run_repo.create_run(
        db,
        organization_id=tenant.org.id,
        agent_id=agent.id,
        agent_version_id=None,
        user_id=by.user_id,
        conversation_id=None,
        surface=RunSurface.WEB.value,
        model_label="m",
        started_at=_days_ago(days_ago),
        is_test=is_test,
    )


def _listed(estate: HousekeepingMemberEstate) -> dict[uuid.UUID, tuple[str, bool, list[str]]]:
    return {
        item.resource_id: (item.resource_type, item.others_use, item.actions)
        for item in estate.items
    }


class TestWhatIsListed:
    async def test_the_review_lists_what_the_member_owns_here_and_has_not_put_away(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        colleague = await tenant.person("builder")
        agent = await tenant.agent(owner=member)
        archived = await tenant.agent(owner=member, status=AgentStatus.ARCHIVED, archived_days=5)
        theirs = await tenant.agent(owner=colleague)
        running = await tenant.routine(agent, creator=member, is_active=True)
        paused = await tenant.routine(agent, creator=member)
        workflow = await tenant.workflow()
        workflow.owner_user_id = member.user_id
        base = await _base(tenant, member)
        personal = await _base(tenant, member, scope="personal")
        skill = await _skill(db, member)
        connection = await _connection(tenant, member)
        key = await _key(tenant, member)
        revoked = await _key(tenant, member, revoked_at=_days_ago(1))
        await tenant.watch(member)
        await db.flush()

        estate = await _estate(db, tenant, member)

        assert _listed(estate) == {
            agent.id: ("agent", False, ["archive", "transfer"]),
            running.id: ("routine", False, ["pause", "archive", "transfer"]),
            paused.id: ("routine", False, ["archive", "transfer"]),
            workflow.id: ("workflow", False, ["archive", "transfer"]),
            base.id: ("knowledge_base", False, ["archive", "transfer"]),
            skill.id: ("skill", False, ["archive", "transfer"]),
            connection.id: ("mcp_connection", False, ["archive"]),
            key.id: ("api_key", False, ["revoke"]),
        }
        assert {archived.id, theirs.id, personal.id, revoked.id}.isdisjoint(_listed(estate))
        assert estate.personal == 2
        assert estate.user_id == member.user_id
        assert estate.since == NOW - timedelta(days=30)

    async def test_a_one_shot_task_trigger_is_not_listed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        agent = await tenant.agent(owner=member)
        routine = await tenant.routine(agent, creator=member)
        task = await tenant.routine(agent, creator=member, one_shot=True)

        estate = await _estate(db, tenant, member)

        assert routine.id in _listed(estate)
        assert task.id not in _listed(estate)

    async def test_the_suggestion_carries_how_much_the_member_owns(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        colleague = await tenant.person("member")
        used = await tenant.agent(owner=member)
        await tenant.agent(owner=member)
        await _run(db, tenant, used, colleague)
        await tenant.watch(member)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        listed = await HousekeepingService(db).findings(tenant.owner, resource_type="member")
        params = {item.resource_id: item.params for item in listed.items}
        found = params[await _membership_id(db, member)]
        assert (found["owned"], found["others_use"], found["personal"]) == (2, 1, 1)


class TestOthersUseIt:
    async def test_an_agent_counts_as_used_only_through_a_counted_run_by_somebody_else(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        colleague = await tenant.person("member")
        by_colleague = await tenant.agent(owner=member)
        by_themselves = await tenant.agent(owner=member)
        long_ago = await tenant.agent(owner=member)
        tested = await tenant.agent(owner=member)
        await _run(db, tenant, by_colleague, colleague)
        await _run(db, tenant, by_themselves, member)
        await _run(db, tenant, long_ago, colleague, days_ago=31)
        await _run(db, tenant, tested, colleague, is_test=True)

        estate = await _estate(db, tenant, member)

        others = {item.resource_id for item in estate.items if item.others_use}
        assert others == {by_colleague.id}

    async def test_a_workflow_public_callers_run_as_its_publisher_is_used(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        public = await tenant.workflow()
        private = await tenant.workflow()
        for workflow, origin in ((public, True), (private, False)):
            workflow.owner_user_id = member.user_id
            run_id = uuid.uuid4()
            db.add(
                WorkflowRun(
                    id=run_id,
                    organization_id=tenant.org.id,
                    workflow_id=workflow.id,
                    draft_graph_snapshot={},
                    root_run_id=run_id,
                    mode="real",
                    status="succeeded",
                    triggered_by="webhook",
                    input={},
                    created_at=_days_ago(3),
                    started_at=_days_ago(3),
                    ended_at=_days_ago(3),
                    execution_principal_user_id=member.user_id,
                    public_origin=origin,
                )
            )
        await db.flush()

        estate = await _estate(db, tenant, member)

        others = {item.resource_id for item in estate.items if item.others_use}
        assert public.id in others
        assert private.id not in others

    async def test_a_knowledge_base_searched_in_somebody_elses_run_is_used(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        colleague = await tenant.person("member")
        agent = await tenant.agent(owner=colleague)
        searched = await _base(tenant, member)
        quiet = await _base(tenant, member)
        run = await _run(db, tenant, agent, colleague)
        db.add(
            KnowledgeSearch(
                organization_id=tenant.org.id,
                run_id=run.id,
                agent_id=agent.id,
                knowledge_base_ids=[searched.id],
                query="refund policy",
                result_count=3,
                created_at=_days_ago(5),
            )
        )
        await db.flush()

        estate = await _estate(db, tenant, member)

        assert _listed(estate)[searched.id][1] is True
        assert _listed(estate)[quiet.id][1] is False

    async def test_a_skill_another_owners_live_agent_binds_is_used(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        colleague = await tenant.person("builder")
        theirs = await _skill(db, member)
        own = await _skill(db, member)
        for owner, skill in ((colleague, theirs), (member, own)):
            agent = await tenant.agent(owner=owner)
            spec = AgentSpec(name="Support").model_dump(mode="json")
            spec["skill_ids"] = [str(skill.id)]
            agent.draft_spec = spec
        await db.flush()

        estate = await _estate(db, tenant, member)

        assert _listed(estate)[theirs.id][1] is True
        assert _listed(estate)[own.id][1] is False


@pytest.mark.security
class TestWhoMayReviewIt:
    async def test_somebody_who_may_not_manage_members_is_told_it_does_not_exist(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        builder = await tenant.person("builder")

        with pytest.raises(NotFoundError):
            await _estate(db, tenant, member, caller=builder)

    async def test_the_member_is_never_shown_their_own_review(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant, role="admin")

        with pytest.raises(NotFoundError):
            await _estate(db, tenant, member, caller=member)

    async def test_an_active_member_has_no_review_to_open(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        active = await tenant.person("builder")

        with pytest.raises(NotFoundError):
            await _estate(db, tenant, active)

    async def test_another_organizations_member_is_not_found(self, db: AsyncSession) -> None:
        here = await Tenant(db).setup()
        there = await Tenant(db).setup()
        member = await _gone_quiet(db, there)
        await HousekeepingService(db).compute(there.org.id, now=NOW)

        with pytest.raises(NotFoundError):
            await HousekeepingService(db).member_estate(
                here.owner, await _membership_id(db, member), now=NOW
            )
        with pytest.raises(NotFoundError):
            await HousekeepingService(db).member_estate(here.owner, uuid.uuid4(), now=NOW)
