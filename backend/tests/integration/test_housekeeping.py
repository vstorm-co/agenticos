"""Housekeeping against a real database: what is flagged, who sees it, and the answers.

What a mock cannot show: that the thresholds compare against the stored archive
and creation times, that an agent with a recorded use is never offered for
deletion, that the nightly pass is idempotent and closes what stopped holding,
that a finding reaches exactly the people who may act on its resource - a
personal one only its owner - and that keeps and snoozes hide what they should.
"""

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.audit import set_impersonator
from app.core.exceptions import AlreadyExistsError, NotFoundError
from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm
from app.db.locks import LockScope, try_hold_subject
from app.db.models.agent import Agent, AgentStatus, AgentVersion
from app.db.models.agent_run import RunStatus
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.custom_role import CustomRole
from app.db.models.housekeeping import HousekeepingFinding, HousekeepingKeep, HousekeepingMute
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.resource_last_use import TRACKING_STARTED, ResourceLastUse, UsageAggregation
from app.db.models.user import User
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_run import WorkflowRetainedSpend, WorkflowRun
from app.repositories import agent_run_repo, housekeeping_repo, personal_data_repo
from app.schemas.housekeeping import HousekeepingKeepCreate, HousekeepingSettingsUpdate
from app.services.agent_registry import AgentRegistryService
from app.services.housekeeping import HousekeepingService
from app.services.workflow_registry import WorkflowRegistryService

pytestmark = pytest.mark.anyio

NOW = datetime.now(UTC).replace(microsecond=0)


def _days_ago(days: int) -> datetime:
    return NOW - timedelta(days=days)


class Tenant:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def setup(self) -> Tenant:
        self.owner = await self.person("owner", first=True)
        await self.tracking_started(days_ago=1000)
        return self

    async def tracking_started(self, *, days_ago: int) -> None:
        await self.db.execute(
            delete(UsageAggregation).where(UsageAggregation.name == TRACKING_STARTED)
        )
        self.db.add(UsageAggregation(name=TRACKING_STARTED, aggregated_through=_days_ago(days_ago)))
        await self.db.flush()

    async def person(self, role: str, *, first: bool = False) -> AuthContext:
        user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
        self.db.add(user)
        await self.db.flush()
        if first:
            self.org = Organization(
                name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id
            )
            self.db.add(self.org)
            await self.db.flush()
        self.db.add(OrganizationMember(organization_id=self.org.id, user_id=user.id, role=role))
        await self.db.flush()
        return AuthContext(user_id=user.id, organization_id=self.org.id, role=role)

    async def give_custom_role(self, person: AuthContext, **permissions: str) -> None:
        """Move `person` onto a new custom role holding `permissions`, e.g. `runs__view="all"`."""
        role = CustomRole(
            organization_id=self.org.id,
            name=f"role-{uuid.uuid4().hex[:8]}",
            permissions={key.replace("__", ":"): scope for key, scope in permissions.items()},
        )
        self.db.add(role)
        await self.db.flush()
        await self.db.execute(
            update(OrganizationMember)
            .where(
                OrganizationMember.organization_id == self.org.id,
                OrganizationMember.user_id == person.user_id,
            )
            .values(role=CUSTOM_ROLE, custom_role_id=role.id)
        )

    async def agent(
        self,
        *,
        owner: AuthContext | None = None,
        status: AgentStatus = AgentStatus.DRAFT,
        archived_days: int | None = None,
        created_days: int = 0,
        published: bool = False,
        published_days: int | None = None,
    ) -> Agent:
        person = owner or self.owner
        agent = Agent(
            organization_id=self.org.id,
            name=f"Agent {uuid.uuid4().hex[:6]}",
            slug=f"a-{uuid.uuid4().hex[:8]}",
            owner_user_id=person.user_id,
            created_by_user_id=person.user_id,
            visibility=Visibility.ORG.value,
            status=status.value,
            archived_at=None if archived_days is None else _days_ago(archived_days),
            created_at=_days_ago(created_days),
        )
        self.db.add(agent)
        await self.db.flush()
        if published:
            version = AgentVersion(
                agent_id=agent.id,
                organization_id=self.org.id,
                version=1,
                spec={},
                created_at=_days_ago(created_days if published_days is None else published_days),
            )
            self.db.add(version)
            await self.db.flush()
            agent.current_version_id = version.id
            await self.db.flush()
        return agent

    async def used(self, agent: Agent) -> None:
        self.db.add(
            ResourceLastUse(
                organization_id=self.org.id,
                resource_type="agent",
                resource_id=agent.id,
                last_used_at=_days_ago(300),
            )
        )
        await self.db.flush()

    async def routine(
        self, agent: Agent, *, creator: AuthContext | None = None, **fields: object
    ) -> AgentTrigger:
        person = creator or self.owner
        defaults: dict[str, object] = {
            "organization_id": self.org.id,
            "agent_id": agent.id,
            "created_by_user_id": person.user_id,
            "is_active": False,
            "schedule_kind": "interval",
            "interval_seconds": 300,
            "prompt": "summarise the day",
            "name": "Daily digest",
            "next_fire_at": NOW,
        }
        trigger = AgentTrigger(**(defaults | fields))
        self.db.add(trigger)
        await self.db.flush()
        return trigger

    async def watch(self, person: AuthContext, **fields: object) -> Watch:
        connection = McpConnection(
            scope="org",
            organization_id=self.org.id,
            name=f"conn-{uuid.uuid4().hex[:8]}",
            url="https://mcp.example.com/sse",
            secret_key_version=1,
        )
        self.db.add(connection)
        await self.db.flush()
        defaults: dict[str, object] = {
            "organization_id": self.org.id,
            "user_id": person.user_id,
            "connection_id": connection.id,
            "title": "Reviews",
            "instructions": "Pull requests waiting on me.",
            "exclusions": [],
            "interval_minutes": 60,
            "is_active": False,
            "next_run_at": NOW,
        }
        watch = Watch(**(defaults | fields))
        self.db.add(watch)
        await self.db.flush()
        return watch

    async def workflow(
        self, *, archived_days: int | None = None, settings: dict[str, object] | None = None
    ) -> Workflow:
        workflow = Workflow(
            organization_id=self.org.id,
            owner_user_id=self.owner.user_id,
            name="Invoices",
            slug=f"wf-{uuid.uuid4().hex[:8]}",
            visibility=Visibility.ORG.value,
            status=(
                WorkflowStatus.ARCHIVED.value
                if archived_days is not None
                else WorkflowStatus.DRAFT.value
            ),
            archived_at=None if archived_days is None else _days_ago(archived_days),
            draft_graph={},
            settings=settings or {},
        )
        self.db.add(workflow)
        await self.db.flush()
        return workflow


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _open(db: AsyncSession, org: Organization) -> set[tuple[str, uuid.UUID, str]]:
    rows = await db.scalars(
        select(HousekeepingFinding).where(
            HousekeepingFinding.organization_id == org.id, HousekeepingFinding.closed_at.is_(None)
        )
    )
    return {(row.resource_type, row.resource_id, row.rule) for row in rows}


class TestRules:
    async def test_archived_past_the_threshold_is_offered_for_deletion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        early = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=179)
        due = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        workflow = await tenant.workflow(archived_days=181)
        fresh_workflow = await tenant.workflow(archived_days=10)
        routine = await tenant.routine(due, archived_at=_days_ago(200))
        await tenant.routine(due, archived_at=_days_ago(200), one_shot=True)
        watch = await tenant.watch(tenant.owner, archived_at=_days_ago(181))

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        found = await _open(db, tenant.org)
        assert ("agent", due.id, "archived_long") in found
        assert ("workflow", workflow.id, "archived_long") in found
        assert ("routine", routine.id, "archived_long") in found
        assert ("watch", watch.id, "archived_long") in found
        assert ("agent", early.id, "archived_long") not in found
        assert ("workflow", fresh_workflow.id, "archived_long") not in found
        assert len(found) == 4

    async def test_an_agent_with_a_recorded_use_is_never_offered_for_deletion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        archived = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=400)
        draft = await tenant.agent(created_days=90)
        await tenant.used(archived)
        await tenant.used(draft)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    async def test_an_agent_from_before_uses_were_recorded_is_never_offered_for_deletion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await tenant.tracking_started(days_ago=30)
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=400, created_days=500)
        await tenant.agent(created_days=90)
        archived = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        draft = await tenant.agent(created_days=20)

        await HousekeepingService(db).update_settings(
            tenant.owner, HousekeepingSettingsUpdate.model_validate({"agent": {"days": 14}})
        )
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == {
            ("agent", archived.id, "archived_long"),
            ("agent", draft.id, "no_history"),
        }

    async def test_without_a_tracking_start_no_agent_is_taken_for_unused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await db.execute(delete(UsageAggregation).where(UsageAggregation.name == TRACKING_STARTED))
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        await tenant.agent(created_days=90)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    async def test_a_never_published_draft_past_the_agent_threshold_has_no_history(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        old = await tenant.agent(created_days=61)
        await tenant.agent(created_days=59)
        published = await tenant.agent(
            created_days=90, status=AgentStatus.PUBLISHED, published=True
        )

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        finding = await db.scalar(
            select(HousekeepingFinding).where(HousekeepingFinding.rule == "no_history")
        )
        assert await _open(db, tenant.org) == {
            ("agent", old.id, "no_history"),
            ("agent", published.id, "agent_unused"),
        }
        assert finding is not None
        assert finding.reason_key == "never_published"
        assert finding.params["days"] == 61

    async def test_a_draft_published_since_the_pass_is_no_longer_offered_for_deletion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        draft = await tenant.agent(created_days=61)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        assert draft.id in {f.resource_id for f in (await service.findings(tenant.owner)).items}

        version = AgentVersion(agent_id=draft.id, organization_id=tenant.org.id, version=1, spec={})
        db.add(version)
        await db.flush()
        draft.current_version_id = version.id
        draft.status = AgentStatus.PUBLISHED.value
        await db.flush()

        assert draft.id not in {f.resource_id for f in (await service.findings(tenant.owner)).items}

    async def test_a_disabled_type_or_a_longer_threshold_raises_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        await tenant.agent(created_days=61)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {"delete_after_archived": {"enabled": False}, "agent": {"enabled": False}}
            ),
        )

        await service.compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    async def test_another_organizations_resources_are_never_flagged_here(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        await other.agent(status=AgentStatus.ARCHIVED, archived_days=400)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()
        assert await _open(db, other.org) == set()


class TestTheNightlyPass:
    async def test_running_twice_refreshes_rather_than_duplicates(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)

        first = await service.compute(tenant.org.id, now=NOW)
        second = await service.compute(tenant.org.id, now=NOW + timedelta(days=1))

        assert (first.opened, first.refreshed, first.closed) == (1, 0, 0)
        assert (second.opened, second.refreshed, second.closed) == (0, 1, 0)
        finding = await db.scalar(select(HousekeepingFinding))
        assert finding is not None
        assert finding.params["days"] == 182
        assert finding.first_seen_at == NOW

    async def test_a_restored_resource_has_its_finding_closed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        agent.status = AgentStatus.DRAFT.value
        agent.archived_at = None
        agent.created_at = NOW
        await db.flush()
        result = await service.compute(tenant.org.id, now=NOW)

        assert result.closed == 1
        assert await _open(db, tenant.org) == set()

    async def test_an_organization_that_is_gone_computes_nothing(self, db: AsyncSession) -> None:
        result = await HousekeepingService(db).compute(uuid.uuid4(), now=NOW)

        assert (result.opened, result.refreshed, result.closed) == (0, 0, 0)


class TestVisibility:
    async def test_an_agent_finding_reaches_those_who_may_edit_the_agent(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        author = await tenant.person("member")
        colleague = await tenant.person("member")
        viewer = await tenant.person("viewer")
        agent = await tenant.agent(owner=author, status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        assert [
            (f.resource_id, f.resource_name) for f in (await service.findings(author)).items
        ] == [(agent.id, agent.name)]
        assert [f.resource_id for f in (await service.findings(tenant.owner)).items] == [agent.id]
        assert (await service.findings(colleague)).total == 0
        assert (await service.findings(viewer)).total == 0

    async def test_a_personal_finding_reaches_its_owner_and_never_an_admin(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        admin = await tenant.person("admin")
        watch = await tenant.watch(member, archived_at=_days_ago(200))
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        mine = await service.findings(member)
        assert [(f.resource_id, f.resource_name) for f in mine.items] == [(watch.id, "Reviews")]
        assert mine.items[0].personal is True
        assert (await service.findings(admin)).total == 0
        assert (await service.summary(admin)).items == []

    async def test_a_personal_finding_follows_the_resources_own_rule_for_its_owner(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        watch = await tenant.watch(member, archived_at=_days_ago(200))
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        finding = (await service.findings(member)).items[0]
        key = replace(member, api_key_id=uuid.uuid4(), key_scopes=frozenset({Perm.AGENTS_VIEW}))

        assert finding.resource_id == watch.id
        assert (await service.findings(key)).total == 0
        with pytest.raises(NotFoundError):
            await service.snooze(key, finding.id, "1w")
        set_impersonator(uuid.uuid4())
        try:
            assert (await service.findings(member)).total == 0
            with pytest.raises(NotFoundError):
                await service.snooze(member, finding.id, "1w")
        finally:
            set_impersonator(None)

    async def test_a_routine_reaches_its_creator_and_the_agents_editors(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        stranger = await tenant.person("member")
        agent = await tenant.agent(status=AgentStatus.PUBLISHED, published=True)
        routine = await tenant.routine(agent, creator=member, archived_at=_days_ago(200))
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        assert [
            (f.resource_id, f.resource_name) for f in (await service.findings(member)).items
        ] == [(routine.id, "Daily digest")]
        assert [f.resource_id for f in (await service.findings(tenant.owner)).items] == [routine.id]
        assert (await service.findings(stranger)).total == 0

    async def test_a_routine_nobody_named_is_listed_with_an_empty_name(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(status=AgentStatus.PUBLISHED, published=True)
        routine = await tenant.routine(agent, archived_at=_days_ago(200), name=None)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        assert [
            (f.resource_id, f.resource_name) for f in (await service.findings(tenant.owner)).items
        ] == [(routine.id, "")]

    async def test_amounts_are_shown_only_to_those_who_may_see_spending(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await tenant.agent(owner=member, status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        await db.execute(
            HousekeepingFinding.__table__.update().values(estimated_monthly_usd=Decimal("4.5"))
        )

        admin_summary = await service.summary(tenant.owner)
        member_summary = await service.summary(member)

        assert admin_summary.money_visible is True
        assert admin_summary.items[0].estimated_monthly_usd == Decimal("4.5")
        assert member_summary.money_visible is False
        assert member_summary.items[0].estimated_monthly_usd is None
        assert (await service.findings(member)).items[0].estimated_monthly_usd is None

    async def test_a_type_whose_suggestions_name_no_amount_has_none_in_the_summary(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        await tenant.workflow(archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        await db.execute(
            HousekeepingFinding.__table__.update()
            .where(HousekeepingFinding.resource_type == "agent")
            .values(estimated_monthly_usd=Decimal("4.5"))
        )

        summary = await service.summary(tenant.owner)

        assert [(i.resource_type, i.estimated_monthly_usd) for i in summary.items] == [
            ("agent", Decimal("4.5")),
            ("workflow", None),
        ]

    async def test_a_type_saving_in_another_currency_adds_each_part_converted_and_rounded(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        tenant.org.reporting_quote = {"currency": "EUR", "units_per_usd": "0.92"}
        for _ in range(3):
            await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        await db.execute(
            HousekeepingFinding.__table__.update().values(estimated_monthly_usd=Decimal("10.104"))
        )

        [item] = (await service.summary(tenant.owner)).items
        [*_, week] = (await service.weekly(tenant.owner, now=NOW)).weeks

        assert item.estimated_monthly_usd == Decimal("30.30")
        assert item.estimated_monthly_reported == Decimal("27.90")
        assert week.estimated_monthly_reported == Decimal("27.90")

    async def test_a_suggestion_about_a_resource_archived_since_is_no_longer_listed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        draft = await tenant.agent(created_days=61)
        archived = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        draft.status = AgentStatus.ARCHIVED.value
        draft.archived_at = NOW
        await db.flush()

        assert [f.resource_id for f in (await service.findings(tenant.owner)).items] == [
            archived.id
        ]
        assert [
            (i.resource_type, i.count) for i in (await service.summary(tenant.owner)).items
        ] == [("agent", 1)]
        assert await _open(db, tenant.org) == {
            ("agent", archived.id, "archived_long"),
            ("agent", draft.id, "no_history"),
        }

    async def test_a_delete_suggestion_about_a_resource_restored_since_is_no_longer_listed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        kept = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        workflow = await tenant.workflow(archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        workflow.archived_at = None
        await db.flush()

        assert [f.resource_id for f in (await service.findings(tenant.owner)).items] == [kept.id]
        assert [
            (i.resource_type, i.count) for i in (await service.summary(tenant.owner)).items
        ] == [("agent", 1)]

    async def test_filters_and_pages_apply_after_visibility(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        first = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        second = await tenant.agent(created_days=61)
        await tenant.workflow(archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        agents = await service.findings(tenant.owner, resource_type="agent", limit=1)
        drafts = await service.findings(tenant.owner, rule="no_history")
        one = await service.findings(tenant.owner, resource_id=first.id)

        assert agents.total == 2
        assert len(agents.items) == 1
        assert [f.resource_id for f in drafts.items] == [second.id]
        assert [f.resource_id for f in one.items] == [first.id]


class TestKeeps:
    async def test_a_keep_closes_the_findings_and_holds_through_the_next_pass(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        keep = await service.record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="agent",
                resource_id=agent.id,
                reason="seasonal",
                note="Needed every December",
                duration="3m",
            ),
        )
        await service.compute(tenant.org.id)

        assert await _open(db, tenant.org) == set()
        assert keep.expires_at is not None
        audit = await db.scalar(
            select(AppAdminAuditLog).where(AppAdminAuditLog.action == "housekeeping.keep_recorded")
        )
        assert audit is not None
        assert "Needed every December" not in str(audit.details)
        author = await db.get(User, tenant.owner.subject_id)
        assert author is not None
        author.full_name = "Ada Lovelace"
        await db.flush()
        usage = await service.usage(tenant.owner, "agent", agent.id)
        assert usage.keep is not None
        assert usage.keep.note == "Needed every December"
        assert usage.keep.decided_by_name == "Ada Lovelace"
        assert author.email not in usage.model_dump_json()

    async def test_a_keep_whose_author_is_gone_still_shows_without_a_name(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        service = HousekeepingService(db)
        keep = await service.record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="agent", resource_id=agent.id, reason="seasonal", duration="3m"
            ),
        )
        # What deleting the author's account leaves behind: the foreign key is SET NULL.
        keep.decided_by_user_id = None
        await db.flush()

        usage = await service.usage(tenant.owner, "agent", agent.id)

        assert usage.keep is not None
        assert usage.keep.reason == "seasonal"
        assert usage.keep.decided_by_name is None

    async def test_a_list_names_the_kept_rows_the_caller_may_act_on_and_who_kept_them(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        mine = await tenant.agent()
        member = await tenant.person("member")
        theirs = await tenant.agent(owner=member)
        unkept = await tenant.agent()
        service = HousekeepingService(db)
        for agent, author in ((mine, tenant.owner), (theirs, member)):
            await service.record_keep(
                author,
                HousekeepingKeepCreate(
                    resource_type="agent", resource_id=agent.id, reason="seasonal", duration="3m"
                ),
            )
        await service.record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="workflow",
                resource_id=(await tenant.workflow()).id,
                reason="other",
                duration="never",
            ),
        )
        author = await db.get(User, member.subject_id)
        assert author is not None
        author.full_name = "Olivia Park"
        await db.flush()

        as_owner = (await service.keeps(tenant.owner, resource_type="agent")).items
        as_member = (await service.keeps(member, resource_type="agent")).items

        assert {keep.resource_id for keep in as_owner} == {mine.id, theirs.id}
        assert unkept.id not in {keep.resource_id for keep in as_owner}
        assert [(keep.resource_id, keep.decided_by_name) for keep in as_member] == [
            (theirs.id, "Olivia Park")
        ]
        assert author.email not in str([keep.model_dump_json() for keep in as_owner])

    async def test_no_keep_is_listed_while_housekeeping_is_off(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        service = HousekeepingService(db)
        await service.record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="agent", resource_id=agent.id, reason="seasonal", duration="3m"
            ),
        )
        await service.update_settings(tenant.owner, HousekeepingSettingsUpdate(enabled=False))

        assert (await service.keeps(tenant.owner, resource_type="agent")).items == []

    async def test_a_second_keep_is_refused_until_the_first_expires(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        service = HousekeepingService(db)
        data = HousekeepingKeepCreate(
            resource_type="agent", resource_id=agent.id, reason="other", duration="never"
        )
        first = await service.record_keep(tenant.owner, data)

        with pytest.raises(AlreadyExistsError):
            await service.record_keep(tenant.owner, data)

        first.expires_at = NOW - timedelta(days=1)
        await db.flush()
        second = await service.record_keep(tenant.owner, data)
        await db.refresh(first)
        assert first.revoked_at is not None
        assert second.expires_at is None

    async def test_keeping_what_the_caller_may_not_act_on_is_not_found(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        viewer = await tenant.person("viewer")
        agent = await tenant.agent()

        with pytest.raises(NotFoundError):
            await HousekeepingService(db).record_keep(
                viewer,
                HousekeepingKeepCreate(
                    resource_type="agent", resource_id=agent.id, reason="other", duration="6m"
                ),
            )

    async def test_a_keep_is_withdrawn_by_its_author_or_an_editor_only(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        author = await tenant.person("member")
        stranger = await tenant.person("member")
        agent = await tenant.agent(owner=author)
        service = HousekeepingService(db)
        data = HousekeepingKeepCreate(
            resource_type="agent", resource_id=agent.id, reason="other", duration="never"
        )
        keep = await service.record_keep(author, data)

        with pytest.raises(NotFoundError):
            await service.revoke_keep(stranger, keep.id)
        await service.revoke_keep(tenant.owner, keep.id)
        with pytest.raises(NotFoundError):
            await service.revoke_keep(author, keep.id)

        again = await service.record_keep(author, data)
        await service.revoke_keep(author, again.id)
        revoked = await db.scalars(
            select(HousekeepingKeep).where(HousekeepingKeep.revoked_at.is_not(None))
        )
        assert len(list(revoked)) == 2

    @pytest.mark.security
    async def test_an_author_who_lost_access_cannot_withdraw_their_keep(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        author = await tenant.person("member")
        agent = await tenant.agent(owner=author)
        service = HousekeepingService(db)
        keep = await service.record_keep(
            author,
            HousekeepingKeepCreate(
                resource_type="agent", resource_id=agent.id, reason="other", duration="never"
            ),
        )
        agent.owner_user_id = agent.created_by_user_id = tenant.owner.user_id
        await db.flush()

        with pytest.raises(NotFoundError):
            await service.revoke_keep(author, keep.id)
        await service.revoke_keep(tenant.owner, keep.id)

    async def test_erasing_the_author_clears_the_note_and_keeps_the_decision(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        await HousekeepingService(db).record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="agent",
                resource_id=agent.id,
                reason="used_outside_platform",
                note="Called by the billing cron",
                duration="never",
            ),
        )

        cleared = await personal_data_repo.clear_keep_notes_of(db, tenant.owner.subject_id)

        keep = await db.scalar(select(HousekeepingKeep))
        assert cleared == 1
        assert keep is not None
        assert keep.note is None
        assert keep.reason == "used_outside_platform"


class TestSnoozes:
    async def test_a_snooze_hides_the_finding_from_one_person_only(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        finding = (await service.findings(tenant.owner)).items[0]

        week = (await service.snooze(tenant.owner, finding.id, "1w")).until
        again = await service.snooze(tenant.owner, finding.id, "1m")

        assert again.until - week > timedelta(days=22)
        assert (await service.summary(tenant.owner)).items == []
        assert (await service.findings(tenant.owner)).items[0].snoozed_until == again.until
        assert (await service.summary(admin)).items[0].count == 1

        await service.unsnooze(tenant.owner, finding.id)
        assert (await service.summary(tenant.owner)).items[0].count == 1

    async def test_snoozing_a_finding_the_caller_cannot_see_is_not_found(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        viewer = await tenant.person("viewer")
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        finding = (await service.findings(tenant.owner)).items[0]

        with pytest.raises(NotFoundError):
            await service.snooze(viewer, finding.id, "1w")
        with pytest.raises(NotFoundError):
            await service.unsnooze(viewer, uuid.uuid4())


class TestMutes:
    async def test_never_hides_the_resource_from_one_person_across_every_count(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        await db.execute(HousekeepingFinding.__table__.update().values(first_seen_at=_days_ago(20)))

        await service.mute(tenant.owner, "agent", agent.id)
        await service.mute(tenant.owner, "agent", agent.id)

        assert (await service.findings(tenant.owner)).items == []
        assert (await service.summary(tenant.owner)).items == []
        assert {week.count for week in (await service.weekly(tenant.owner)).weeks} == {0}
        assert (await service.usage(tenant.owner, "agent", agent.id)).muted is True
        assert (await service.findings(admin)).total == 1
        assert (await service.weekly(admin)).weeks[-2].count == 1
        assert (await service.usage(admin, "agent", agent.id)).muted is False

        await service.unmute(tenant.owner, "agent", agent.id)
        assert (await service.summary(tenant.owner)).items[0].count == 1
        assert (await service.usage(tenant.owner, "agent", agent.id)).muted is False

    async def test_never_outlives_the_finding_and_covers_every_rule(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        await service.mute(tenant.owner, "agent", agent.id)

        await db.execute(delete(HousekeepingFinding))
        await service.compute(tenant.org.id, now=NOW + timedelta(days=1))

        assert await _open(db, tenant.org)
        assert (await service.findings(tenant.owner)).items == []
        assert (await service.summary(tenant.owner)).items == []

    async def test_never_on_a_resource_the_caller_cannot_act_on_is_not_found(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        viewer = await tenant.person("viewer")
        agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)

        with pytest.raises(NotFoundError):
            await service.mute(viewer, "agent", agent.id)
        assert await db.scalar(select(HousekeepingMute)) is None

    async def test_a_person_lists_their_own_never_choices_on_resources_that_remain(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        kept = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        gone = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.mute(tenant.owner, "agent", kept.id)
        await service.mute(tenant.owner, "agent", gone.id)
        await service.mute(admin, "agent", gone.id)
        await db.delete(gone)
        await db.flush()

        [muted] = (await service.mutes(tenant.owner, resource_type="agent")).items
        assert (muted.resource_id, muted.resource_name) == (kept.id, kept.name)
        assert (await service.mutes(admin, resource_type="agent")).items == []
        assert (await service.mutes(tenant.owner, resource_type="skill")).items == []
        keyed = AuthContext(user_id=None, organization_id=tenant.org.id, role="owner")
        assert (await service.mutes(keyed, resource_type="agent")).items == []

    async def test_a_persons_mutes_go_with_their_account(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.mute(admin, "agent", agent.id)
        await service.mute(tenant.owner, "agent", agent.id)

        await db.execute(delete(User).where(User.id == admin.user_id))

        remaining = (await db.scalars(select(HousekeepingMute.user_id))).all()
        assert remaining == [tenant.owner.user_id]


class TestUsage:
    async def test_an_agents_usage_names_its_routines_and_its_cost(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(owner=member, status=AgentStatus.PUBLISHED, published=True)
        routine = await tenant.routine(agent, creator=member)
        run = await agent_run_repo.create_run(
            db,
            organization_id=tenant.org.id,
            agent_id=agent.id,
            agent_version_id=agent.current_version_id,
            user_id=member.user_id,
            conversation_id=None,
            surface="web",
            model_label="m",
            started_at=NOW - timedelta(days=2),
        )
        run.status = RunStatus.COMPLETED.value
        run.cost_usd = Decimal("1.25")
        await db.flush()
        service = HousekeepingService(db)

        as_admin = await service.usage(tenant.owner, "agent", agent.id)
        as_member = await service.usage(member, "agent", agent.id)
        routine_usage = await service.usage(tenant.owner, "routine", routine.id)

        assert as_admin.cost_30d_usd == Decimal("1.25")
        assert as_member.cost_30d_usd is None
        assert [d.resource_id for d in as_admin.dependants] == [routine.id]
        assert as_admin.last_used_at is None
        assert as_admin.unused_since is not None
        assert routine_usage.dependants == []

    async def test_a_watch_and_a_workflow_report_their_own_usage(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        watch = await tenant.watch(tenant.owner)
        workflow = await tenant.workflow()
        service = HousekeepingService(db)

        watch_usage = await service.usage(tenant.owner, "watch", watch.id)
        workflow_usage = await service.usage(tenant.owner, "workflow", workflow.id)

        assert watch_usage.cost_30d_usd == Decimal(0)
        assert workflow_usage.last_used_at is None
        assert workflow_usage.cost_30d_usd == Decimal(0)

    async def test_a_workflow_never_run_is_idle_since_it_was_created(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        workflow = await tenant.workflow()
        pruned = await tenant.workflow(settings={"run_retention_days": 7})

        usage = await HousekeepingService(db).usage(tenant.owner, "workflow", workflow.id)
        unknown = await HousekeepingService(db).usage(tenant.owner, "workflow", pruned.id)

        assert usage.unused_since == workflow.created_at
        assert unknown.unused_since is None

    async def test_a_workflow_counts_called_runs_and_the_spend_retention_kept(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        workflow = await tenant.workflow(settings={"run_retention_days": 7})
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
                triggered_by="api",
                input={},
                started_at=_days_ago(2),
                ended_at=_days_ago(2),
                spent_cost=Decimal("1.00"),
                child_cost=Decimal("0.50"),
            )
        )
        db.add(
            WorkflowRetainedSpend(
                run_id=uuid.uuid4(),
                organization_id=tenant.org.id,
                workflow_id=workflow.id,
                admitted_at=_days_ago(1),
                cost_usd=Decimal("0.25"),
            )
        )
        await db.flush()

        usage = await HousekeepingService(db).usage(tenant.owner, "workflow", workflow.id)

        assert usage.cost_30d_usd == Decimal("1.75")
        assert usage.last_used_at == _days_ago(1)
        assert usage.unused_since == _days_ago(1)

    async def test_usage_of_what_the_caller_may_not_act_on_is_not_found(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        viewer = await tenant.person("viewer")
        agent = await tenant.agent()

        with pytest.raises(NotFoundError):
            await HousekeepingService(db).usage(viewer, "agent", agent.id)


class TestArchiveTime:
    async def test_archiving_records_the_time_and_restoring_clears_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        workflow = await tenant.workflow()
        agents = AgentRegistryService(db)
        workflows = WorkflowRegistryService(db)

        await agents.archive(tenant.owner, agent.id)
        await workflows.archive(tenant.owner, workflow.id)
        await db.refresh(agent)
        await db.refresh(workflow)
        assert agent.archived_at is not None
        assert workflow.archived_at is not None

        await agents.unarchive(tenant.owner, agent.id)
        await workflows.unarchive(tenant.owner, workflow.id)
        await db.refresh(agent)
        await db.refresh(workflow)
        assert agent.archived_at is None
        assert workflow.archived_at is None


AT = datetime(2026, 12, 9, 12, tzinfo=UTC)
"""A Wednesday; its week started on Monday, 7 December."""


async def _seen(
    db: AsyncSession, resource_id: uuid.UUID, *, first: datetime, closed: datetime | None = None
) -> None:
    await db.execute(
        HousekeepingFinding.__table__.update()
        .where(HousekeepingFinding.resource_id == resource_id)
        .values(first_seen_at=first, closed_at=closed)
    )


class TestWeekly:
    async def test_each_week_counts_what_was_open_at_its_end(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        kept = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        cleared = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        await _seen(db, kept.id, first=datetime(2026, 11, 4, tzinfo=UTC))
        await _seen(
            db,
            cleared.id,
            first=datetime(2026, 10, 1, tzinfo=UTC),
            closed=datetime(2026, 11, 18, tzinfo=UTC),
        )
        await db.execute(
            HousekeepingFinding.__table__.update()
            .where(HousekeepingFinding.resource_id == kept.id)
            .values(estimated_monthly_usd=Decimal("4.5"))
        )

        series = await service.weekly(tenant.owner, now=AT)

        assert series.money_visible is True
        assert [(w.week_start, w.count, w.estimated_monthly_usd) for w in series.weeks] == [
            (date(2026, 10, 19), 1, None),
            (date(2026, 10, 26), 1, None),
            (date(2026, 11, 2), 2, Decimal("4.5")),
            (date(2026, 11, 9), 2, Decimal("4.5")),
            (date(2026, 11, 16), 1, Decimal("4.5")),
            (date(2026, 11, 23), 1, Decimal("4.5")),
            (date(2026, 11, 30), 1, Decimal("4.5")),
            (date(2026, 12, 7), 1, Decimal("4.5")),
        ]

    async def test_this_week_is_what_the_summary_counts_now(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        await tenant.workflow(archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        series = await service.weekly(tenant.owner)
        summary = await service.summary(tenant.owner)

        assert series.weeks[-1].count == sum(item.count for item in summary.items) == 2

    async def test_a_member_who_may_not_see_spending_gets_no_amounts(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await tenant.agent(owner=member, status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        await db.execute(
            HousekeepingFinding.__table__.update().values(estimated_monthly_usd=Decimal("4.5"))
        )

        series = await service.weekly(member)

        assert series.money_visible is False
        assert series.weeks[-1].count == 1
        assert {week.estimated_monthly_usd for week in series.weeks} == {None}

    async def test_a_deleted_resource_counts_for_its_owner_or_whoever_holds_the_settings(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        shared = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        personal = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        closed = datetime(2026, 12, 1, tzinfo=UTC)
        await _seen(db, shared.id, first=datetime(2026, 11, 2, tzinfo=UTC), closed=closed)
        await _seen(db, personal.id, first=datetime(2026, 11, 16, tzinfo=UTC), closed=closed)
        await db.execute(
            HousekeepingFinding.__table__.update()
            .where(HousekeepingFinding.resource_id == personal.id)
            .values(owner_user_id=member.user_id)
        )
        await db.execute(delete(Agent).where(Agent.id.in_([shared.id, personal.id])))

        by_owner = await service.weekly(tenant.owner, now=AT)
        by_member = await service.weekly(member, now=AT)

        assert [week.count for week in by_owner.weeks] == [0, 0, 1, 1, 1, 1, 0, 0]
        assert [week.count for week in by_member.weeks] == [0, 0, 0, 0, 1, 1, 0, 0]

    async def test_weeks_start_on_monday_in_the_callers_own_zone(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        sunday_noon = datetime(2026, 12, 6, 12, tzinfo=UTC)
        service = HousekeepingService(db)

        in_utc = await service.weekly(tenant.owner, now=sunday_noon)
        user = await db.get(User, tenant.owner.user_id)
        assert user is not None
        user.time_zone = "Pacific/Auckland"
        await db.flush()
        in_auckland = await service.weekly(tenant.owner, now=sunday_noon)

        assert in_utc.weeks[-1].week_start == date(2026, 11, 30)
        assert in_auckland.weeks[-1].week_start == date(2026, 12, 7)
        assert len(in_auckland.weeks) == 8

    async def test_a_context_with_no_subject_counts_in_utc(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        series = await HousekeepingService(db).weekly(AuthContext.anonymous(tenant.org.id), now=AT)

        assert series.weeks[-1].week_start == date(2026, 12, 7)
        assert {week.count for week in series.weeks} == {0}


class TestNobodySignedIn:
    async def test_a_context_with_no_subject_sees_and_reaches_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        anonymous = AuthContext.anonymous(tenant.org.id)

        assert (await service.findings(anonymous)).total == 0
        assert (
            await housekeeping_repo.resources(
                db, organization_id=tenant.org.id, resource_type="agent", ids=[]
            )
            == []
        )


class TestSettings:
    async def test_a_change_keeps_the_other_types_and_is_audited(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        service = HousekeepingService(db)

        first = await service.update_settings(
            tenant.owner, HousekeepingSettingsUpdate.model_validate({"agent": {"days": 90}})
        )
        second = await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {"agent": {"enabled": False}, "skill": {}, "workflow": None}
            ),
        )
        nothing = await service.update_settings(tenant.owner, HousekeepingSettingsUpdate())

        assert first.agent.days == 90
        assert (second.agent.enabled, second.agent.days) == (False, 90)
        assert nothing == second
        assert (await service.settings(tenant.owner)) == second
        entries = list(
            await db.scalars(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.action == "housekeeping.settings_updated"
                )
            )
        )
        assert [entry.details for entry in entries] == [
            {
                "fields": ["agent"],
                "changes": [{"setting": "agent", "value": "days", "before": 60, "after": 90}],
            },
            {
                "fields": ["agent"],
                "changes": [
                    {"setting": "agent", "value": "enabled", "before": True, "after": False}
                ],
            },
        ]

    async def test_settings_of_an_organization_that_is_gone_are_not_found(
        self, db: AsyncSession
    ) -> None:
        ghost = AuthContext(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), role="owner")
        service = HousekeepingService(db)

        with pytest.raises(NotFoundError):
            await service.settings(ghost)
        with pytest.raises(NotFoundError):
            await service.update_settings(ghost, HousekeepingSettingsUpdate())


@pytest.mark.parametrize("decision", ["pass", "keep"])
async def test_a_pass_and_a_keep_in_one_organization_wait_for_each_other(
    engine: AsyncEngine, db: AsyncSession, tenant: Tenant, decision: str
) -> None:
    """A pass that read the keeps before a Keep committed would reopen what it closed."""
    service = HousekeepingService(db)
    if decision == "pass":
        await service.compute(tenant.org.id, now=NOW)
    else:
        agent = await tenant.agent()
        await service.record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="agent", resource_id=agent.id, reason="other", duration="3m"
            ),
        )

    async with async_sessionmaker(engine)() as other:
        held = not await try_hold_subject(
            other, LockScope.HOUSEKEEPING_PER_ORGANIZATION, tenant.org.id
        )
        elsewhere = await try_hold_subject(
            other, LockScope.HOUSEKEEPING_PER_ORGANIZATION, uuid.uuid4()
        )
        await other.rollback()

    assert held
    assert elsewhere
