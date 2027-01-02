"""A department's monthly budget: what it meters, who hears, and what it exports (#2072)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.budget import BudgetScope
from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.group import Group, GroupMember
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.repositories import agent_run_repo, group_repo
from app.schemas.group import GroupCreate, GroupUpdate
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.group import GroupService
from app.services.group_spend import GroupSpendService
from app.services.notifications import NotificationService
from app.services.spend import month_start

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _person(db: AsyncSession, email: str | None = None) -> User:
    user = User(
        email=email or f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True
    )
    db.add(user)
    await db.flush()
    return user


class _Org:
    """An organization with an owner, an agent, and a way to add people and runs."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def build(self) -> _Org:
        self.owner = await _person(self.db)
        self.organization = Organization(
            name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=self.owner.id
        )
        self.db.add(self.organization)
        await self.db.flush()
        self.db.add(
            OrganizationMember(
                organization_id=self.organization.id, user_id=self.owner.id, role="owner"
            )
        )
        self.agent = Agent(
            organization_id=self.organization.id,
            owner_user_id=self.owner.id,
            name="Payables",
            slug=f"payables-{uuid.uuid4().hex[:8]}",
            draft_spec=AgentSpec(name="Payables").model_dump(mode="json"),
            visibility=Visibility.ORG.value,
        )
        self.db.add(self.agent)
        await self.db.flush()
        return self

    @property
    def owner_ctx(self) -> Principal:
        return Principal(
            user_id=self.owner.id,
            organization_id=self.organization.id,
            active_member_role=OrgRoleName.OWNER,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    async def member(self, email: str | None = None) -> Principal:
        person = await _person(self.db, email)
        self.db.add(
            OrganizationMember(
                organization_id=self.organization.id, user_id=person.id, role="member"
            )
        )
        await self.db.flush()
        return Principal(
            user_id=person.id,
            organization_id=self.organization.id,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    async def department(
        self, name: str, cap: str | None, *people: Principal, lead: Principal | None = None
    ) -> Group:
        group = Group(
            organization_id=self.organization.id,
            name=name,
            monthly_budget_usd=Decimal(cap) if cap else None,
        )
        self.db.add(group)
        await self.db.flush()
        for person in people:
            assert person.user_id is not None
            self.db.add(
                GroupMember(group_id=group.id, user_id=person.user_id, is_lead=person is lead)
            )
        await self.db.flush()
        return group

    async def run(
        self,
        who: Principal | None,
        cost: str,
        *,
        last_month: bool = False,
        publisher_fallback: bool = False,
        surface: str = "web",
        routine: tuple[str, uuid.UUID] | None = None,
    ) -> AgentRun:
        started = month_start() - timedelta(days=3) if last_month else datetime.now(UTC)
        run = AgentRun(
            organization_id=self.organization.id,
            agent_id=self.agent.id,
            user_id=who.user_id if who else None,
            status="completed",
            surface=surface,
            cost_usd=Decimal(cost),
            started_at=started,
            initiated_by_publisher_fallback=publisher_fallback,
            routine_kind=routine[0] if routine else "trigger",
            routine_origin_id=routine[1] if routine else None,
            routine_policy={} if routine and routine[0] == "watch" else None,
        )
        self.db.add(run)
        await self.db.flush()
        return run


async def _notices(db: AsyncSession, event: NotificationEventType) -> list[tuple[uuid.UUID, str]]:
    rows = await db.execute(
        select(Notification.recipient_user_id, Notification.summary).where(
            Notification.event_type == event.value
        )
    )
    return [(recipient, summary) for recipient, summary in rows.all()]


class TestWhatADepartmentMeters:
    async def test_its_month_is_what_its_members_ran_this_month(self, db: AsyncSession) -> None:
        org = await _Org(db).build()
        anna, bob, outsider = await org.member(), await org.member(), await org.member()
        finance = await org.department("Finance", "10", anna, bob)
        await org.run(anna, "2.50")
        await org.run(bob, "1.00")
        await org.run(outsider, "9.00")
        await org.run(anna, "5.00", last_month=True)

        spent = await agent_run_repo.sum_cost_since(
            db, organization_id=org.organization.id, since=month_start(), group_id=finance.id
        )

        assert spent == Decimal("3.50")

    async def test_only_capped_departments_bind_and_each_has_its_leads(
        self, db: AsyncSession
    ) -> None:
        org = await _Org(db).build()
        anna, lead = await org.member(), await org.member()
        finance = await org.department("Finance", "10", anna, lead, lead=lead)
        await org.department("Book club", None, anna)
        other = await _Org(db).build()
        await other.department("Elsewhere", "5", anna)
        assert anna.user_id is not None

        capped = await group_repo.capped_groups_for_member(
            db, organization_id=org.organization.id, user_id=anna.user_id
        )

        assert [(group.id, group.monthly_budget_usd) for group in capped] == [
            (finance.id, Decimal("10.000000"))
        ]
        assert await group_repo.lead_ids(db, [finance.id]) == [lead.user_id]


class TestWhoHears:
    async def test_a_department_that_crosses_80_percent_warns_its_lead_once(
        self, db: AsyncSession
    ) -> None:
        org = await _Org(db).build()
        anna, lead = await org.member(), await org.member()
        await org.department("Finance", "10", anna, lead, lead=lead)
        notifier = NotificationService(db)

        await notifier.department_budget_warnings(await org.run(anna, "7.00"))
        assert await _notices(db, NotificationEventType.BUDGET_WARNING) == []

        await notifier.department_budget_warnings(await org.run(anna, "1.50"))
        await notifier.department_budget_warnings(await org.run(anna, "0.10"))

        warned = await _notices(db, NotificationEventType.BUDGET_WARNING)
        assert sorted(recipient for recipient, _ in warned) == sorted([org.owner.id, lead.user_id])
        assert {summary for _, summary in warned} == {
            "Finance has used 85% of its $10.00 monthly budget."
        }

    async def test_a_run_nobody_started_warns_nobody(self, db: AsyncSession) -> None:
        org = await _Org(db).build()
        await NotificationService(db).department_budget_warnings(await org.run(None, "50"))

        assert await _notices(db, NotificationEventType.BUDGET_WARNING) == []

    async def test_a_department_cap_stopping_a_run_tells_its_lead_and_the_admins(
        self, db: AsyncSession
    ) -> None:
        org = await _Org(db).build()
        anna, lead = await org.member(), await org.member()
        await org.department("Finance", "1", anna, lead, lead=lead)
        run = await org.run(anna, "1.20")

        await NotificationService(db).budget_exceeded(
            run,
            agent=org.agent,
            spec=AgentSpec(name="Payables"),
            reason="Finance department monthly budget exhausted",
            scope=BudgetScope.GROUP,
        )

        told = {
            recipient for recipient, _ in await _notices(db, NotificationEventType.BUDGET_EXCEEDED)
        }
        assert told == {org.owner.id, lead.user_id}
        assert anna.user_id not in told


class TestTheSpendPage:
    async def test_every_department_with_its_month_costliest_first(self, db: AsyncSession) -> None:
        org = await _Org(db).build()
        anna, bob = await org.member(), await org.member()
        finance = await org.department("Finance", "10", anna, bob)
        sales = await org.department("Sales", None, bob)
        idle = await org.department("Legal", "5")
        await org.run(anna, "3")
        await org.run(bob, "1")

        month = await GroupSpendService(db).month(org.owner_ctx)

        assert month.since == month_start()
        assert [(item.group_id, item.spent_usd, item.run_count) for item in month.items] == [
            (finance.id, Decimal("4"), 2),
            (sales.id, Decimal("1"), 1),
            (idle.id, Decimal("0"), 0),
        ]

    async def test_a_run_no_department_cap_held_is_not_counted_against_one(
        self, db: AsyncSession
    ) -> None:
        """Codex on #2062: a run made in a member's name but under no department
        cap - a widget visitor the publisher stands in for, or a routine - spent
        the cap anyway, and refused the member's own next run."""
        org = await _Org(db).build()
        anna = await org.member("anna@acme.example")
        finance = await org.department("Finance", "10", anna)
        await org.run(anna, "2")
        await org.run(anna, "50", publisher_fallback=True)

        month = await GroupSpendService(db).month(org.owner_ctx)
        baseline = await agent_run_repo.sum_cost_since(
            db, organization_id=org.organization.id, since=month_start(), group_id=finance.id
        )
        export = await GroupSpendService(db).export(org.owner_ctx, finance.id)

        [item] = [item for item in month.items if item.group_id == finance.id]
        assert (item.spent_usd, item.run_count) == (Decimal("2"), 1)
        assert baseline == Decimal("2")
        assert export.content.splitlines()[1:] == ["anna@acme.example,Payables,1,2.000000"]

    async def test_a_members_background_runs_are_not_counted_against_their_department(
        self, db: AsyncSession
    ) -> None:
        """A watch, a nightly briefing and a deleted routine's fire carry the person's
        name, but no department cap ever holds them - so they must not spend one and
        then refuse the person's own chat."""
        org = await _Org(db).build()
        anna = await org.member("anna@acme.example")
        finance = await org.department("Finance", "10", anna)
        await org.run(anna, "2")
        await org.run(anna, "30", surface="proactive", routine=("watch", uuid.uuid4()))
        await org.run(anna, "20", surface="proactive")
        await org.run(anna, "40", surface="schedule", routine=("trigger", uuid.uuid4()))

        month = await GroupSpendService(db).month(org.owner_ctx)
        baseline = await agent_run_repo.sum_cost_since(
            db, organization_id=org.organization.id, since=month_start(), group_id=finance.id
        )
        export = await GroupSpendService(db).export(org.owner_ctx, finance.id)

        [item] = [item for item in month.items if item.group_id == finance.id]
        assert (item.spent_usd, item.run_count) == (Decimal("2"), 1)
        assert baseline == Decimal("2")
        assert export.content.splitlines()[1:] == ["anna@acme.example,Payables,1,2.000000"]

    async def test_a_departments_platform_work_costs_money_and_is_not_a_run(
        self, db: AsyncSession
    ) -> None:
        """Follow-up questions are proposed inside a member's own chat, so the cap
        holds their cost; nobody asked for them, so they are no run of theirs."""
        org = await _Org(db).build()
        anna = await org.member("anna@acme.example")
        bob = await org.member("bob@acme.example")
        finance = await org.department("Finance", "10", anna, bob)
        await org.run(anna, "2")
        await org.run(anna, "1")
        await org.run(anna, "0.25", surface="follow_ups")
        await org.run(bob, "0.5", surface="follow_ups")
        await org.run(anna, "40", surface="schedule", routine=("trigger", uuid.uuid4()))
        await org.run(anna, "30", surface="proactive", routine=("watch", uuid.uuid4()))

        month = await GroupSpendService(db).month(org.owner_ctx)
        held = await agent_run_repo.sum_cost_since(
            db, organization_id=org.organization.id, since=month_start(), group_id=finance.id
        )
        export = await GroupSpendService(db).export(org.owner_ctx, finance.id)

        [item] = [item for item in month.items if item.group_id == finance.id]
        assert (item.spent_usd, item.run_count) == (Decimal("3.75"), 2)
        assert held == item.spent_usd
        assert export.content.splitlines()[1:] == [
            "anna@acme.example,Payables,2,3.250000",
            "bob@acme.example,Payables,0,0.500000",
        ]

    async def test_the_export_is_a_row_per_member_and_agent(self, db: AsyncSession) -> None:
        org = await _Org(db).build()
        anna = await org.member("anna@acme.example")
        lead = await org.member("lead@acme.example")
        finance = await org.department("Finance", "10", anna, lead, lead=lead)
        await org.run(anna, "2")
        await org.run(anna, "1")
        await org.run(lead, "0.5")

        export = await GroupSpendService(db).export(lead, finance.id)

        assert export.content.splitlines() == [
            "member,agent,runs,cost_usd",
            "anna@acme.example,Payables,2,3.000000",
            "lead@acme.example,Payables,1,0.500000",
        ]
        assert export.filename.startswith("Finance-spend-")
        assert export.row_count == 2

    async def test_an_export_over_the_cap_is_refused_not_cut_short(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Codex on #2062: the department export read and built every row."""
        from app.core.exceptions import ExportTooLargeError
        from app.services import exporting, group_spend

        org = await _Org(db).build()
        anna = await org.member("anna@acme.example")
        bob = await org.member("bob@acme.example")
        finance = await org.department("Finance", "10", anna, bob)
        await org.run(anna, "2")
        await org.run(bob, "1")
        monkeypatch.setattr(group_spend, "MAX_EXPORT_ROWS", 1)
        monkeypatch.setattr(exporting, "MAX_EXPORT_ROWS", 1)

        with pytest.raises(ExportTooLargeError) as refused:
            await GroupSpendService(db).export(org.owner_ctx, finance.id)

        assert refused.value.details == {"row_count": 2, "max_rows": 1}

    async def test_a_member_who_neither_sees_spend_nor_leads_is_refused(
        self, db: AsyncSession
    ) -> None:
        org = await _Org(db).build()
        anna = await org.member()
        finance = await org.department("Finance", "10", anna)
        service = GroupSpendService(db)

        with pytest.raises(AuthorizationError):
            await service.export(anna, finance.id)
        keyless = Principal(
            user_id=None,
            organization_id=org.organization.id,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        with pytest.raises(AuthorizationError):
            await service.export(keyless, finance.id)
        with pytest.raises(NotFoundError):
            await service.export(org.owner_ctx, uuid.uuid4())

    async def test_a_leads_key_without_runs_view_does_not_carry_the_lead(
        self, db: AsyncSession
    ) -> None:
        """Codex on #2062: a narrow key exported the department's spend."""
        from dataclasses import replace

        from app.core.permissions import Perm

        org = await _Org(db).build()
        lead = await org.member()
        finance = await org.department("Finance", "10", lead, lead=lead)
        service = GroupSpendService(db)
        narrow = replace(lead, api_key_id=uuid.uuid4(), key_scopes=frozenset({Perm.AGENTS_VIEW}))
        reading = replace(lead, api_key_id=uuid.uuid4(), key_scopes=frozenset({Perm.RUNS_VIEW}))

        with pytest.raises(AuthorizationError):
            await service.export(narrow, finance.id)
        assert (await service.export(reading, finance.id)).filename.startswith("Finance-spend-")


class TestSettingTheCap:
    async def test_a_cap_is_set_kept_and_removed(self, db: AsyncSession) -> None:
        org = await _Org(db).build()
        service = GroupService(db)
        owner = org.owner.id

        ctx = Principal(
            user_id=owner,
            organization_id=org.organization.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        group = await service.create(
            ctx,
            GroupCreate(name="Finance", monthly_budget_usd=Decimal("50")),
        )
        assert group.monthly_budget_usd == Decimal("50")

        renamed, _count = await service.update(ctx, group.id, GroupUpdate(name="Finance & Ops"))
        assert renamed.monthly_budget_usd == Decimal("50")

        uncapped, _count = await service.update(ctx, group.id, GroupUpdate(monthly_budget_usd=None))
        assert uncapped.monthly_budget_usd is None
