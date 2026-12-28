"""The skill rules against a real database: skills no run loads, and forks nobody reads.

What a mock cannot show: that "not loaded" is read from the last-use copy the
daily pass writes from real runs, so a Builder test never keeps a skill in use;
that a skill bound to an agent that ran within the threshold is never flagged;
that a fork read by an agent's draft or served to a run is left alone; and that a
skill or a fork reaches only those who may edit the skill.
"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentStatus, AgentVersion
from app.db.models.agent_environment import AgentEnvironment
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.housekeeping import HousekeepingFinding
from app.db.models.resource_grant import Visibility
from app.db.models.resource_last_use import ResourceLastUse
from app.db.models.skill import Skill
from app.db.models.skill_usage import RunSkillUse
from app.db.models.skill_version import SkillFork, SkillVersion, SkillVersionSource
from app.repositories import agent_run_repo, skill_version_repo
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.schemas.skill_version import SkillForkCreate
from app.services.housekeeping import HousekeepingService
from app.services.skill_versions import SkillVersionService
from app.services.skills import SkillService
from app.services.usage import UsageService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago, _open

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _skill(
    db: AsyncSession,
    tenant: Tenant,
    *,
    created_days: int = 200,
    archived_days: int | None = None,
    owner: AuthContext | None = None,
    visibility: Visibility = Visibility.ORG,
) -> Skill:
    skill = await SkillService(db).create(
        owner or tenant.owner,
        name=f"skill-{uuid.uuid4().hex[:8]}",
        description="How refunds work",
        content="Refunds reach the original payment method.",
        visibility=visibility,
    )
    skill.created_at = _days_ago(created_days)
    skill.archived_at = None if archived_days is None else _days_ago(archived_days)
    await db.flush()
    return skill


async def _loaded(db: AsyncSession, tenant: Tenant, skill: Skill, *, days_ago: int) -> None:
    db.add(
        ResourceLastUse(
            organization_id=tenant.org.id,
            resource_type="skill",
            resource_id=skill.id,
            last_used_at=_days_ago(days_ago),
        )
    )
    await db.flush()


async def _run(
    db: AsyncSession, tenant: Tenant, agent: Agent, *, days_ago: int, is_test: bool = False
) -> AgentRun:
    return await agent_run_repo.create_run(
        db,
        organization_id=tenant.org.id,
        agent_id=agent.id,
        agent_version_id=None,
        user_id=tenant.owner.user_id,
        conversation_id=None,
        surface=RunSurface.WEB.value,
        model_label="m",
        started_at=_days_ago(days_ago),
        is_test=is_test,
    )


def _spec(skill: Skill | None = None, fork: SkillFork | None = None) -> dict[str, object]:
    spec = AgentSpec(name="Support").model_dump(mode="json")
    if skill is not None:
        spec["skill_ids"] = [str(skill.id)]
    if skill is not None and fork is not None:
        spec["skill_bindings"] = [{"skill_id": str(skill.id), "fork_id": str(fork.id)}]
    return spec


async def _binding(
    db: AsyncSession, agent: Agent, skill: Skill, fork: SkillFork | None = None
) -> None:
    agent.draft_spec = _spec(skill, fork)
    await db.flush()


async def _served(
    db: AsyncSession, tenant: Tenant, agent: Agent, skill: Skill, fork: SkillFork | None = None
) -> None:
    """The agent's draft binds nothing; the version its environment serves binds the skill."""
    agent.draft_spec = _spec()
    version = AgentVersion(
        agent_id=agent.id, organization_id=tenant.org.id, version=2, spec=_spec(skill, fork)
    )
    db.add(version)
    await db.flush()
    db.add(
        AgentEnvironment(
            organization_id=tenant.org.id,
            agent_id=agent.id,
            name="production",
            version_id=version.id,
            is_default=True,
        )
    )
    await db.flush()


async def _fork(
    db: AsyncSession,
    tenant: Tenant,
    skill: Skill,
    *,
    created_days: int = 31,
    own_version: bool = True,
) -> SkillFork:
    """A fork of `skill`, with a version of its own unless it should serve its base."""
    assert skill.latest_version_id is not None
    read = await SkillVersionService(db).create_fork(
        tenant.owner,
        skill.id,
        SkillForkCreate(
            name=f"fork-{uuid.uuid4().hex[:6]}", from_version_id=skill.latest_version_id
        ),
    )
    fork = await skill_version_repo.get_fork(
        db, read.id, organization_id=tenant.org.id, skill_id=skill.id
    )
    assert fork is not None
    fork.created_at = _days_ago(created_days)
    if own_version:
        version = SkillVersion(
            organization_id=tenant.org.id,
            skill_id=skill.id,
            fork_id=fork.id,
            number=1,
            description="How refunds work, formally",
            content="Refunds reach the store credit.",
            source=SkillVersionSource.EDIT.value,
        )
        db.add(version)
        await db.flush()
        fork.latest_version_id = version.id
    await db.flush()
    return fork


async def _finding(
    db: AsyncSession, resource_id: uuid.UUID, rule: str
) -> HousekeepingFinding | None:
    return await db.scalar(
        select(HousekeepingFinding).where(
            HousekeepingFinding.resource_id == resource_id,
            HousekeepingFinding.rule == rule,
            HousekeepingFinding.closed_at.is_(None),
        )
    )


class TestSkillUnused:
    async def test_sixty_days_without_a_load_is_suggested_for_archiving(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        fresh = await _skill(db, tenant, created_days=59)
        due = await _skill(db, tenant, created_days=60)
        late = await _skill(db, tenant, created_days=61)
        recently = await _skill(db, tenant)
        await _loaded(db, tenant, recently, days_ago=10)
        long_ago = await _skill(db, tenant)
        await _loaded(db, tenant, long_ago, days_ago=90)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, fresh.id, "skill_unused") is None
        assert await _finding(db, due.id, "skill_unused") is not None
        assert await _finding(db, recently.id, "skill_unused") is None
        flagged = await _finding(db, late.id, "skill_unused")
        assert flagged is not None
        assert flagged.reason_key == "not_loaded"
        assert flagged.params["days"] == 61
        assert flagged.params["last_loaded_at"] is None
        assert flagged.estimated_monthly_usd is None
        old = await _finding(db, long_ago.id, "skill_unused")
        assert old is not None
        assert old.params["last_loaded_at"] == _days_ago(90).isoformat()

    async def test_only_a_load_in_a_counted_run_keeps_a_skill_in_use(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(created_days=0)
        loaded = await _skill(db, tenant)
        tested = await _skill(db, tenant)
        listed = await _skill(db, tenant)
        for skill, is_test, how in (
            (loaded, False, {"loaded": True}),
            (tested, True, {"loaded": True}),
            (listed, False, {"loaded": False}),
        ):
            run = await _run(db, tenant, agent, days_ago=10, is_test=is_test)
            db.add(
                RunSkillUse(
                    organization_id=tenant.org.id,
                    run_id=run.id,
                    agent_id=agent.id,
                    skill_id=skill.id,
                    created_at=_days_ago(10),
                    **how,
                )
            )
        await db.flush()

        await UsageService(db).aggregate(now=NOW)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, loaded.id, "skill_unused") is None
        assert await _finding(db, tested.id, "skill_unused") is not None
        assert await _finding(db, listed.id, "skill_unused") is not None

    async def test_a_skill_bound_to_an_agent_that_ran_is_never_flagged(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        running = await tenant.agent(status=AgentStatus.PUBLISHED, published=True, created_days=200)
        await _run(db, tenant, running, days_ago=10)
        drafted = await tenant.agent(created_days=0)
        idle = await tenant.agent(status=AgentStatus.PUBLISHED, published=True, created_days=200)
        by_running = await _skill(db, tenant)
        by_draft = await _skill(db, tenant)
        by_idle = await _skill(db, tenant)
        await _served(db, tenant, running, by_running)
        await _binding(db, drafted, by_draft)
        await _served(db, tenant, idle, by_idle)

        await UsageService(db).aggregate(now=NOW)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, by_running.id, "skill_unused") is None
        flagged = await _finding(db, by_draft.id, "skill_unused")
        assert flagged is not None
        assert flagged.params["agents"] == 1
        assert await _finding(db, idle.id, "agent_unused") is not None
        assert await _finding(db, by_idle.id, "skill_unused") is None

    async def test_an_archived_skill_is_left_to_the_delete_rule(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        archived = await _skill(db, tenant, archived_days=200)
        recent = await _skill(db, tenant, archived_days=10)
        bound = await _skill(db, tenant, archived_days=200)
        await _binding(db, await tenant.agent(created_days=0), bound)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, archived.id, "skill_unused") is None
        assert await _finding(db, archived.id, "archived_long") is not None
        assert await _finding(db, recent.id, "archived_long") is None
        assert await _finding(db, bound.id, "archived_long") is None

    async def test_a_skill_an_agent_stops_binding_is_offered_for_deletion_at_once(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        freed = await _skill(db, tenant, archived_days=200)
        still_bound = await _skill(db, tenant, archived_days=200)
        agent = await tenant.agent(created_days=0)
        await _binding(db, agent, freed)
        await _binding(db, await tenant.agent(created_days=0), still_bound)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        assert await _finding(db, freed.id, "archived_long") is None

        agent.draft_spec = _spec()
        await db.flush()
        resources = [("skill", freed.id), ("skill", still_bound.id)]

        assert await service.freed(tenant.org.id, resources=resources) == 1
        assert await _finding(db, freed.id, "archived_long") is not None
        assert await _finding(db, still_bound.id, "archived_long") is None
        assert await service.freed(tenant.org.id, resources=resources) == 0

    async def test_nothing_is_offered_when_freed_while_housekeeping_is_off(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        freed = await _skill(db, tenant, archived_days=200)
        service = HousekeepingService(db)
        await service.update_settings(tenant.owner, HousekeepingSettingsUpdate(enabled=False))

        assert await service.freed(tenant.org.id, resources=[("skill", freed.id)]) == 0
        assert await service.freed(tenant.org.id, resources=[]) == 0
        assert await _finding(db, freed.id, "archived_long") is None

    async def test_a_restored_skill_is_no_longer_offered_for_deletion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        skill = await _skill(db, tenant, archived_days=200)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        assert (await service.findings(tenant.owner, resource_id=skill.id)).total == 1

        await SkillService(db).unarchive(tenant.owner, skill.id)

        assert (await service.findings(tenant.owner, resource_id=skill.id)).total == 0
        assert (await service.summary(tenant.owner)).items == []

    async def test_a_disabled_skill_type_raises_nothing_for_skills_or_forks(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        skill = await _skill(db, tenant)
        fork = await _fork(db, tenant, skill)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner, HousekeepingSettingsUpdate.model_validate({"skill": {"enabled": False}})
        )

        await service.compute(tenant.org.id, now=NOW)

        assert {(resource_id, rule) for _, resource_id, rule in await _open(db, tenant.org)} & {
            (skill.id, "skill_unused"),
            (fork.id, "fork_unused"),
        } == set()


class TestForkUnused:
    async def test_a_fork_nobody_reads_for_thirty_days_is_suggested_for_archiving(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        skill = await _skill(db, tenant)
        await _loaded(db, tenant, skill, days_ago=1)
        young = await _fork(db, tenant, skill, created_days=29)
        idle = await _fork(db, tenant, skill, created_days=31)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, young.id, "fork_unused") is None
        flagged = await _finding(db, idle.id, "fork_unused")
        assert flagged is not None
        assert flagged.resource_type == "skill_fork"
        assert flagged.params["skill_id"] == str(skill.id)
        assert flagged.params["skill_name"] == skill.name
        assert flagged.params["days"] == 30

    async def test_a_fork_an_agent_reads_or_a_run_was_served_is_left_alone(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        skill = await _skill(db, tenant)
        await _loaded(db, tenant, skill, days_ago=1)
        drafted = await _fork(db, tenant, skill)
        served = await _fork(db, tenant, skill)
        archived = await _fork(db, tenant, skill)
        archived.archived_at = _days_ago(5)
        await _binding(db, await tenant.agent(created_days=0), skill, drafted)
        own = SkillVersion(
            organization_id=tenant.org.id,
            skill_id=skill.id,
            fork_id=served.id,
            number=2,
            description="How refunds work",
            content="Refunds reach the store credit.",
            source=SkillVersionSource.EDIT.value,
        )
        db.add(own)
        await db.flush()
        run = await _run(db, tenant, await tenant.agent(created_days=0), days_ago=10)
        run.skill_version_ids = [own.id]
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, drafted.id, "fork_unused") is None
        assert await _finding(db, served.id, "fork_unused") is None
        assert await _finding(db, archived.id, "fork_unused") is None

    async def test_a_fork_serving_its_base_is_never_suggested(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        """A run served through such a fork records only the base, a main-line version."""
        skill = await _skill(db, tenant)
        await _loaded(db, tenant, skill, days_ago=1)
        base_only = await _fork(db, tenant, skill, own_version=False)
        edited = await _fork(db, tenant, skill)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert base_only.latest_version_id is None
        assert await _finding(db, base_only.id, "fork_unused") is None
        assert await _finding(db, edited.id, "fork_unused") is not None

    async def test_the_fork_list_offers_exactly_the_forks_housekeeping_suggests(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        """A run through a fork with no version of its own records the base it served."""
        skill = await _skill(db, tenant)
        await _loaded(db, tenant, skill, days_ago=1)
        idle = await _fork(db, tenant, skill)
        base_only = await _fork(db, tenant, skill, own_version=False)
        drafted = await _fork(db, tenant, skill)
        served = await _fork(db, tenant, skill)
        young = await _fork(db, tenant, skill, created_days=29)
        await _binding(db, await tenant.agent(created_days=0), skill, drafted)
        through_base = await _run(db, tenant, await tenant.agent(created_days=0), days_ago=5)
        through_base.skill_version_ids = [base_only.base_version_id]
        through_own = await _run(db, tenant, await tenant.agent(created_days=0), days_ago=5)
        through_own.skill_version_ids = [served.latest_version_id]
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        listed = await SkillVersionService(db).list_forks(tenant.owner, skill.id)

        suggested = {
            fork.id
            for fork in (idle, base_only, drafted, served, young)
            if await _finding(db, fork.id, "fork_unused") is not None
        }
        offered = {fork.id for fork in listed.items if fork.archive_candidate}
        assert suggested == offered == {idle.id}

    async def test_a_fork_only_an_archived_agent_serves_is_suggested(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        first = await _skill(db, tenant)
        second = await _skill(db, tenant)
        for skill in (first, second):
            await _loaded(db, tenant, skill, days_ago=1)
        live = await _fork(db, tenant, first)
        left = await _fork(db, tenant, second)
        await _served(db, tenant, await tenant.agent(created_days=0), first, live)
        await _served(
            db,
            tenant,
            await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=3),
            second,
            left,
        )

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, live.id, "fork_unused") is None
        assert await _finding(db, left.id, "fork_unused") is not None

    async def test_a_fork_waits_while_its_skill_is_suggested(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        skill = await _skill(db, tenant)
        fork = await _fork(db, tenant, skill)
        archived_skill = await _skill(db, tenant)
        of_archived = await _fork(db, tenant, archived_skill)
        archived_skill.archived_at = _days_ago(10)
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, skill.id, "skill_unused") is not None
        assert await _finding(db, fork.id, "fork_unused") is None
        assert await _finding(db, of_archived.id, "fork_unused") is None


class TestVisibility:
    async def test_a_skill_and_its_fork_reach_only_those_who_may_edit_the_skill(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        private = await _skill(db, tenant, visibility=Visibility.PRIVATE)
        fork = await _fork(db, tenant, private)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        service = HousekeepingService(db)

        owner_sees = {f.resource_id for f in (await service.findings(tenant.owner)).items}
        member_sees = {f.resource_id for f in (await service.findings(member)).items}

        assert private.id in owner_sees
        assert private.id not in member_sees
        assert fork.id not in member_sees

    async def test_a_fork_is_shown_once_its_skill_is_in_use(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        skill = await _skill(db, tenant)
        await _loaded(db, tenant, skill, days_ago=1)
        fork = await _fork(db, tenant, skill)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        listed = (
            await HousekeepingService(db).findings(tenant.owner, resource_type="skill_fork")
        ).items

        assert [(f.resource_id, f.resource_name) for f in listed] == [(fork.id, fork.name)]


class TestUsage:
    async def test_a_skills_usage_names_its_agents_and_shows_no_cost(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        skill = await _skill(db, tenant)
        await _loaded(db, tenant, skill, days_ago=5)
        agent = await tenant.agent(created_days=0)
        await _binding(db, agent, skill)

        usage = await HousekeepingService(db).usage(tenant.owner, "skill", skill.id)

        assert usage.last_used_at == _days_ago(5)
        assert usage.cost_30d_usd is None
        assert [(d.resource_type, d.resource_id) for d in usage.dependants] == [("agent", agent.id)]
        assert usage.hidden_dependants == 0
        assert NOW - timedelta(days=6) < (usage.unused_since or NOW)
