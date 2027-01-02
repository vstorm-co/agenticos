"""Which agents use a skill, a context file or a knowledge base (#2075)."""

import uuid
from dataclasses import replace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.permissions import Perm
from app.db.models.agent import Agent, AgentStatus
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import GrantLevel, ResourceGrant, Visibility
from app.db.models.user import User
from app.repositories import agent_repo
from app.repositories.agent import BoundResourceField
from app.services.agent_registry import AgentRegistryService
from app.services.authz.types import Credential, Execution, Principal
from app.services.resource_usage import (
    agents_drafting_skills,
    agents_serving_skills,
    agents_using,
)

pytestmark = pytest.mark.anyio


async def _person(db: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    return user


async def _organization(db: AsyncSession) -> tuple[Organization, Principal]:
    owner = await _person(db)
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(organization)
    await db.flush()
    db.add(OrganizationMember(organization_id=organization.id, user_id=owner.id, role="owner"))
    await db.flush()
    return organization, Principal(
        user_id=owner.id,
        organization_id=organization.id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _spec(
    name: str, ids: list[uuid.UUID], *, specialist: bool, field: BoundResourceField = "skill_ids"
) -> AgentSpec:
    """A draft binding `ids` under `field` - the agent's own, or through an inline specialist."""
    if not specialist:
        return AgentSpec.model_validate({"name": name, field: ids})
    billing = {
        "name": "billing",
        "description": "Bills.",
        "instructions": "Bill.",
        field: [str(resource_id) for resource_id in ids],
    }
    return AgentSpec.model_validate(
        {"name": name, "capabilities": [{"id": "subagents", "config": {"inline": [billing]}}]}
    )


async def _agent(
    db: AsyncSession,
    ctx: Principal,
    name: str,
    *,
    skill_ids: list[uuid.UUID] | None = None,
    visibility: Visibility = Visibility.ORG,
    status: AgentStatus = AgentStatus.DRAFT,
    specialist: bool = False,
    field: BoundResourceField = "skill_ids",
) -> Agent:
    spec = _spec(name, skill_ids or [], specialist=specialist, field=field).model_dump(mode="json")
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        owner_user_id=ctx.user_id,
        name=name,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        visibility=visibility.value,
        status=status.value,
        draft_spec=spec,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _configuration_grant(db: AsyncSession, ctx: Principal, agent: Agent) -> None:
    db.add(
        ResourceGrant(
            organization_id=ctx.organization_id,
            subject_user_id=ctx.user_id,
            resource_type="agent",
            resource_id=agent.id,
            level=GrantLevel.READ.value,
        )
    )
    await db.flush()


async def test_each_resource_names_the_agents_binding_it_in_name_order(db: AsyncSession) -> None:
    _, owner = await _organization(db)
    refunds, unused = uuid.uuid4(), uuid.uuid4()
    await _agent(db, owner, "Support", skill_ids=[refunds])
    billing = await _agent(db, owner, "Billing", skill_ids=[refunds])
    billing.avatar_url = "test/agent-avatar.png"
    billing.avatar_color = 4
    await db.flush()
    await _agent(db, owner, "Sales")

    used = await agents_using(db, owner, field="skill_ids", resource_ids=[refunds, unused])

    assert [agent.name for agent in used[refunds]] == ["Billing", "Support"]
    assert used[refunds][0].slug == billing.slug
    assert used[refunds][0].has_avatar is True
    assert used[refunds][0].avatar_color == 4
    assert used[unused] == []


async def test_an_archived_agent_uses_nothing(db: AsyncSession) -> None:
    _, owner = await _organization(db)
    refunds = uuid.uuid4()
    await _agent(db, owner, "Retired", skill_ids=[refunds], status=AgentStatus.ARCHIVED)

    used = await agents_using(db, owner, field="skill_ids", resource_ids=[refunds])

    assert used[refunds] == []


async def test_another_organizations_agent_is_never_named(db: AsyncSession) -> None:
    _, mine = await _organization(db)
    _, theirs = await _organization(db)
    shared_id = uuid.uuid4()
    await _agent(db, theirs, "Theirs", skill_ids=[shared_id])

    used = await agents_using(db, mine, field="skill_ids", resource_ids=[shared_id])

    assert used[shared_id] == []


async def test_a_private_agent_is_not_named_to_somebody_who_cannot_see_it(
    db: AsyncSession,
) -> None:
    organization, owner = await _organization(db)
    member = await _person(db)
    db.add(OrganizationMember(organization_id=organization.id, user_id=member.id, role="member"))
    await db.flush()
    as_member = Principal(
        user_id=member.id,
        organization_id=organization.id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    refunds = uuid.uuid4()
    await _agent(db, owner, "Private", skill_ids=[refunds], visibility=Visibility.PRIVATE)
    shared = await _agent(db, owner, "Shared", skill_ids=[refunds])
    await _configuration_grant(db, as_member, shared)

    used = await agents_using(db, as_member, field="skill_ids", resource_ids=[refunds])

    assert [agent.name for agent in used[refunds]] == ["Shared"]


async def test_nothing_asked_is_nothing_queried(db: AsyncSession) -> None:
    _, owner = await _organization(db)

    assert await agents_using(db, owner, field="context_ids", resource_ids=[]) == {}
    assert await agents_serving_skills(db, owner, skill_ids=[]) == {}
    assert await agents_drafting_skills(db, owner, skill_ids=[]) == {}


async def test_a_draft_drafts_the_skills_its_inline_specialists_bind(db: AsyncSession) -> None:
    _, owner = await _organization(db)
    refunds, invoices, unused = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await _agent(db, owner, "Support", skill_ids=[refunds], specialist=True)
    await _agent(db, owner, "Billing", skill_ids=[refunds, invoices])

    drafted = await agents_drafting_skills(db, owner, skill_ids=[refunds, invoices, unused])

    assert [agent.name for agent in drafted[refunds]] == ["Billing", "Support"]
    assert [agent.name for agent in drafted[invoices]] == ["Billing"]
    assert drafted[unused] == []


async def test_a_draft_that_only_mentions_a_skill_does_not_draft_it(db: AsyncSession) -> None:
    _, owner = await _organization(db)
    refunds = uuid.uuid4()
    talker = await _agent(db, owner, "Talker")
    talker.draft_spec = AgentSpec(name="Talker", instructions=f"Never load {refunds}.").model_dump(
        mode="json"
    )
    await db.flush()

    drafted = await agents_drafting_skills(db, owner, skill_ids=[refunds])

    assert drafted[refunds] == []


async def test_a_draft_that_does_not_parse_drafts_nothing(db: AsyncSession) -> None:
    _, owner = await _organization(db)
    refunds = uuid.uuid4()
    broken = await _agent(db, owner, "Broken", skill_ids=[refunds])
    broken.draft_spec = {"name": 5, "skill_ids": [str(refunds)]}
    await db.flush()

    drafted = await agents_drafting_skills(db, owner, skill_ids=[refunds])

    assert drafted[refunds] == []


async def test_an_archived_agent_drafts_nothing(db: AsyncSession) -> None:
    _, owner = await _organization(db)
    refunds = uuid.uuid4()
    await _agent(
        db, owner, "Retired", skill_ids=[refunds], status=AgentStatus.ARCHIVED, specialist=True
    )

    drafted = await agents_drafting_skills(db, owner, skill_ids=[refunds])

    assert drafted[refunds] == []


async def test_another_organizations_specialist_never_drafts_a_skill(db: AsyncSession) -> None:
    _, mine = await _organization(db)
    _, theirs = await _organization(db)
    shared_id = uuid.uuid4()
    await _agent(db, theirs, "Theirs", skill_ids=[shared_id], specialist=True)

    drafted = await agents_drafting_skills(db, mine, skill_ids=[shared_id])

    assert drafted[shared_id] == []


async def test_a_private_agents_specialist_is_not_named_to_somebody_who_cannot_see_it(
    db: AsyncSession,
) -> None:
    organization, owner = await _organization(db)
    member = await _person(db)
    db.add(OrganizationMember(organization_id=organization.id, user_id=member.id, role="member"))
    await db.flush()
    as_member = Principal(
        user_id=member.id,
        organization_id=organization.id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    refunds = uuid.uuid4()
    await _agent(
        db, owner, "Private", skill_ids=[refunds], visibility=Visibility.PRIVATE, specialist=True
    )
    shared = await _agent(db, owner, "Shared", skill_ids=[refunds], specialist=True)
    await _configuration_grant(db, as_member, shared)

    drafted = await agents_drafting_skills(db, as_member, skill_ids=[refunds])

    assert [agent.name for agent in drafted[refunds]] == ["Shared"]


@pytest.mark.parametrize("field", ["collection_ids", "context_ids"])
async def test_a_card_names_a_draft_whose_inline_specialist_binds_it(
    db: AsyncSession, field: BoundResourceField
) -> None:
    _, owner = await _organization(db)
    handbook, unused = uuid.uuid4(), uuid.uuid4()
    await _agent(db, owner, "Support", skill_ids=[handbook], specialist=True, field=field)
    await _agent(db, owner, "Billing", skill_ids=[handbook], field=field)
    both = await _agent(db, owner, "Both", skill_ids=[handbook], specialist=True, field=field)
    both.draft_spec = {**both.draft_spec, field: [str(handbook)]}
    await db.flush()

    used = await agents_using(db, owner, field=field, resource_ids=[handbook, unused])

    assert [agent.name for agent in used[handbook]] == ["Billing", "Both", "Support"]
    assert used[unused] == []


@pytest.mark.parametrize("field", ["collection_ids", "context_ids"])
async def test_a_specialist_binding_is_named_only_where_the_caller_may_see_it(
    db: AsyncSession, field: BoundResourceField
) -> None:
    organization, owner = await _organization(db)
    _, theirs = await _organization(db)
    member = await _person(db)
    db.add(OrganizationMember(organization_id=organization.id, user_id=member.id, role="member"))
    await db.flush()
    as_member = Principal(
        user_id=member.id,
        organization_id=organization.id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    handbook = uuid.uuid4()
    shared = await _agent(db, owner, "Shared", skill_ids=[handbook], specialist=True, field=field)
    await _configuration_grant(db, as_member, shared)
    await _agent(
        db,
        owner,
        "Private",
        skill_ids=[handbook],
        visibility=Visibility.PRIVATE,
        specialist=True,
        field=field,
    )
    await _agent(
        db,
        owner,
        "Retired",
        skill_ids=[handbook],
        status=AgentStatus.ARCHIVED,
        specialist=True,
        field=field,
    )
    await _agent(db, theirs, "Theirs", skill_ids=[handbook], specialist=True, field=field)
    talker = await _agent(db, owner, "Talker")
    talker.draft_spec = AgentSpec(name="Talker", instructions=f"Never read {handbook}.").model_dump(
        mode="json"
    )
    await db.flush()

    used = await agents_using(db, as_member, field=field, resource_ids=[handbook])

    assert [agent.name for agent in used[handbook]] == ["Shared"]


async def test_the_first_pass_finds_nested_exact_ids_and_skips_ids_quoted_in_text(
    db: AsyncSession,
) -> None:
    _, owner = await _organization(db)
    refunds, quoted = uuid.uuid4(), uuid.uuid4()
    support = await _agent(db, owner, "Support", skill_ids=[refunds], specialist=True)
    talker = await _agent(db, owner, "Talker")
    talker.draft_spec = AgentSpec(name="Talker", instructions=f"Never load {quoted}.").model_dump(
        mode="json"
    )
    await db.flush()
    found = await agent_repo.drafts_mentioning(
        db, [str(refunds), str(quoted), str(uuid.uuid4())], organization_id=owner.organization_id
    )
    assert [agent.id for agent in found] == [support.id]


@pytest.mark.security
@pytest.mark.parametrize("configuration", [False, True])
async def test_archived_listing_totals_and_facets_follow_configuration_authority(
    db: AsyncSession,
    configuration: bool,
) -> None:
    organization, owner = await _organization(db)
    member = await _person(db)
    db.add(OrganizationMember(organization_id=organization.id, user_id=member.id, role="member"))
    await db.flush()
    ctx = Principal(
        user_id=member.id,
        organization_id=organization.id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    active = await _agent(db, owner, "Active")
    hidden = await _agent(db, owner, "Hidden", status=AgentStatus.ARCHIVED)
    shared = await _agent(db, owner, "Shared", status=AgentStatus.ARCHIVED)
    owned = await _agent(db, ctx, "Owned", status=AgentStatus.ARCHIVED)
    _, elsewhere = await _organization(db)
    foreign = await _agent(db, elsewhere, "Foreign", status=AgentStatus.ARCHIVED)
    for agent in (active, hidden, shared, owned, foreign):
        agent.categories, agent.tags = [agent.name + " category"], [agent.name + " tag"]
    await _configuration_grant(db, ctx, shared)
    scopes = {Perm.AGENTS_VIEW}
    if configuration:
        scopes.add(Perm.AGENTS_CONFIGURATION)
    ctx = replace(ctx, api_key_id=uuid.uuid4(), key_scopes=frozenset(scopes))
    registry = AgentRegistryService(db)
    expected = {active.id, shared.id, owned.id} if configuration else {active.id}
    rows, total = await registry.list_agents(ctx, include_archived=True)
    assert {row.id for row in rows} == expected and total == len(expected)
    categories, tags = await registry.list_labels(ctx, include_archived=True)
    expected_names = {agent.name for agent in (active, shared, owned) if agent.id in expected}
    assert set(categories) == {name + " category" for name in expected_names}
    assert set(tags) == {name + " tag" for name in expected_names}
    current, total = await registry.list_agents(ctx, include_archived=False)
    assert [row.id for row in current] == [active.id] and total == 1
    owner_rows, owner_total = await registry.list_agents(owner, include_archived=True)
    assert {row.id for row in owner_rows} == {active.id, hidden.id, shared.id, owned.id}
    assert owner_total == 4
