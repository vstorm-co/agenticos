"""The SQL behind GET /stats/usage, asked of a real Postgres.

The unit suite proves the service's arithmetic with the repository mocked;
none of it can tell whether `percentile_cont` interpolates, whether day
buckets split on UTC midnight rather than the session's timezone, or whether
COUNT(DISTINCT user_id) really ignores anonymous runs. Those are properties
of the database, so they are asserted against one.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event

from app.core.exceptions import NotFoundError, ValidationError
from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun as AgentRunModel
from app.db.models.agent_run import ApprovalStatus, RunStatus, RunSurface, ToolApproval
from app.db.models.conversation import Conversation, Message
from app.db.models.group import Group, GroupMember
from app.db.models.message_rating import MessageRating
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.repositories import agent_run_repo, message_rating_repo
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.stats import StatsService

pytestmark = pytest.mark.anyio

# A fixed window, so every assertion is about dates the test placed there.
START = datetime(2026, 7, 1, tzinfo=UTC)
END = datetime(2026, 8, 1, tzinfo=UTC)


async def _user(db) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _org_with_owner(db, name: str) -> tuple[Organization, User]:
    owner = await _user(db)
    organization = Organization(
        id=uuid.uuid4(),
        name=name,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(organization)
    await db.flush()
    db.add(
        OrganizationMember(
            id=uuid.uuid4(),
            organization_id=organization.id,
            user_id=owner.id,
            role=OrgRoleName.OWNER.value,
        )
    )
    await db.flush()
    return organization, owner


async def _agent(db, organization: Organization, owner: User, slug: str = "support") -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=organization.id,
        owner_user_id=owner.id,
        slug=slug,
        name=slug.title(),
        draft_spec={"name": slug.title()},
        visibility=Visibility.PRIVATE.value,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _run(
    db,
    *,
    organization: Organization,
    agent: Agent,
    started_at: datetime,
    duration_seconds: float | None = None,
    user_id: uuid.UUID | None = None,
    status: str = RunStatus.COMPLETED.value,
    surface: str = RunSurface.WEB.value,
    provider: str | None = None,
    model_label: str | None = None,
    cost: Decimal = Decimal("0"),
    tool_args_repaired: int = 0,
    partial_reason: str | None = None,
) -> AgentRunModel:
    run = AgentRunModel(
        id=uuid.uuid4(),
        organization_id=organization.id,
        agent_id=agent.id,
        user_id=user_id,
        status=status,
        surface=surface,
        provider=provider,
        model_label=model_label,
        cost_usd=cost,
        tool_args_repaired=tool_args_repaired,
        partial_reason=partial_reason,
        started_at=started_at,
        ended_at=(
            started_at + timedelta(seconds=duration_seconds)
            if duration_seconds is not None
            else None
        ),
    )
    db.add(run)
    await db.flush()
    return run


class TestLatencyPercentiles:
    async def test_percentile_cont_interpolates_over_known_durations(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Latency")
        agent = await _agent(db, organization, owner)
        for seconds in (1, 2, 10):
            await _run(
                db,
                organization=organization,
                agent=agent,
                started_at=START,
                duration_seconds=seconds,
            )

        p50, p95 = await agent_run_repo.latency_percentiles_ms(
            db, organization_id=organization.id, start=START, end=END
        )

        # percentile_cont over [1000, 2000, 10000]: the median is the middle
        # value, p95 interpolates between the 2nd and 3rd (2000 + 0.9 * 8000).
        assert (p50, p95) == (2000.0, 9200.0)

    async def test_an_unfinished_run_does_not_enter_the_distribution(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Parked")
        agent = await _agent(db, organization, owner)
        await _run(db, organization=organization, agent=agent, started_at=START, duration_seconds=2)
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            status=RunStatus.RUNNING.value,
        )

        p50, _p95 = await agent_run_repo.latency_percentiles_ms(
            db, organization_id=organization.id, start=START, end=END
        )

        assert p50 == 2000.0

    async def test_no_finished_runs_answers_null_not_zero(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Fresh")
        agent = await _agent(db, organization, owner)
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            status=RunStatus.RUNNING.value,
        )

        assert await agent_run_repo.latency_percentiles_ms(
            db, organization_id=organization.id, start=START, end=END
        ) == (None, None)


class TestDayBuckets:
    async def test_runs_split_on_utc_midnight_whatever_the_session_timezone(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Midnight")
        agent = await _agent(db, organization, owner)
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=datetime(2026, 7, 1, 23, 30, tzinfo=UTC),
        )
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=datetime(2026, 7, 2, 0, 30, tzinfo=UTC),
        )

        buckets = (
            await agent_run_repo.window_breakdown(
                db, organization_id=organization.id, start=START, end=END
            )
        ).by_day

        assert [
            (day.isoformat(), count) for day, count, _completed, _cost, _partial in buckets
        ] == [
            ("2026-07-01", 1),
            ("2026-07-02", 1),
        ]

    async def test_the_window_edges_are_inclusive_from_and_exclusive_end(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Edges")
        agent = await _agent(db, organization, owner)
        await _run(db, organization=organization, agent=agent, started_at=START)
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=datetime(2026, 7, 31, 23, 59, 59, tzinfo=UTC),
        )
        await _run(db, organization=organization, agent=agent, started_at=END)

        total = await agent_run_repo.count_runs(
            db, organization_id=organization.id, start=START, end=END
        )

        assert total == 2


class TestTimelineBins:
    async def test_runs_land_in_bins_aligned_to_the_start(self, db) -> None:
        """`date_bin` and the service's zero-fill must agree on every bin's instant."""
        organization, owner = await _org_with_owner(db, "Bins")
        agent = await _agent(db, organization, owner)
        for minute, cost, reason in (
            (2, "0.10", None),
            (14, "0.20", "unverified"),
            (16, "0.40", None),
        ):
            await _run(
                db,
                organization=organization,
                agent=agent,
                started_at=START + timedelta(hours=9, minutes=minute),
                cost=Decimal(cost),
                partial_reason=reason,
            )

        bins = await agent_run_repo.runs_by_bin(
            db,
            organization_id=organization.id,
            start=START,
            end=END,
            step=timedelta(minutes=15),
        )

        assert bins == [
            (START + timedelta(hours=9), 2, 2, Decimal("0.30"), 1),
            (START + timedelta(hours=9, minutes=15), 1, 1, Decimal("0.40"), 0),
        ]

    async def test_the_first_run_is_read_inside_the_window_only(self, db) -> None:
        organization, owner = await _org_with_owner(db, "First")
        agent = await _agent(db, organization, owner)
        await _run(db, organization=organization, agent=agent, started_at=START - timedelta(days=1))
        await _run(db, organization=organization, agent=agent, started_at=START + timedelta(days=3))

        inside = await agent_run_repo.window_aggregates(
            db, organization_id=organization.id, start=START, end=END
        )
        after = await agent_run_repo.window_aggregates(
            db, organization_id=organization.id, start=END, end=END + timedelta(days=1)
        )

        assert inside.first_started_at == START + timedelta(days=3)
        assert after.first_started_at is None


class TestHourBuckets:
    async def test_a_cell_is_a_weekday_and_an_hour_in_utc(self, db) -> None:
        # 2026-07-01 is a Wednesday, which Postgres' `dow` calls 3.
        organization, owner = await _org_with_owner(db, "Rhythm")
        agent = await _agent(db, organization, owner)
        for minute in (0, 30):
            await _run(
                db,
                organization=organization,
                agent=agent,
                started_at=datetime(2026, 7, 1, 14, minute, tzinfo=UTC),
            )
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=datetime(2026, 7, 5, 9, 15, tzinfo=UTC),
        )

        cells = await agent_run_repo.runs_by_hour(
            db, organization_id=organization.id, start=START, end=END
        )

        # Sparse: the other 166 slots are absent rather than present with zero.
        assert cells == [(0, 9, 1), (3, 14, 2)]

    async def test_a_run_in_another_organization_is_not_in_the_grid(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Ours")
        agent = await _agent(db, organization, owner)
        other, other_owner = await _org_with_owner(db, "Theirs")
        other_agent = await _agent(db, other, other_owner, slug="theirs")
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=datetime(2026, 7, 1, 14, 0, tzinfo=UTC),
        )
        await _run(
            db,
            organization=other,
            agent=other_agent,
            started_at=datetime(2026, 7, 1, 14, 0, tzinfo=UTC),
        )

        cells = await agent_run_repo.runs_by_hour(
            db, organization_id=organization.id, start=START, end=END
        )

        assert cells == [(3, 14, 1)]


class TestDayMeasures:
    async def test_a_day_carries_its_completed_count_and_its_cost(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Measured")
        agent = await _agent(db, organization, owner)
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=datetime(2026, 7, 3, 10, 0, tzinfo=UTC),
            cost=Decimal("0.40"),
        )
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=datetime(2026, 7, 3, 11, 0, tzinfo=UTC),
            status=RunStatus.FAILED.value,
            cost=Decimal("0.10"),
        )

        buckets = (
            await agent_run_repo.window_breakdown(
                db, organization_id=organization.id, start=START, end=END
            )
        ).by_day

        # A failed run cost money and counts as a run; it is not completed.
        assert buckets == [(date(2026, 7, 3), 2, 1, Decimal("0.50"), 0)]


class TestTenantAndScopeBoundaries:
    async def test_another_organizations_runs_never_enter_the_numbers(self, db) -> None:
        home, home_owner = await _org_with_owner(db, "Home")
        other, other_owner = await _org_with_owner(db, "Other")
        home_agent = await _agent(db, home, home_owner)
        other_agent = await _agent(db, other, other_owner)
        await _run(
            db,
            organization=home,
            agent=home_agent,
            started_at=START,
            user_id=home_owner.id,
            cost=Decimal("1"),
        )
        await _run(
            db,
            organization=other,
            agent=other_agent,
            started_at=START,
            user_id=home_owner.id,
            cost=Decimal("9"),
        )

        ctx = Principal(
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=home_owner.id,
            organization_id=home.id,
        )
        result = await StatsService(db).usage(
            ctx, from_date=START.date(), to_date=END.date() - timedelta(days=1)
        )

        # The other tenant's run is owned by the same user - the exact case an
        # owner-keyed query would leak.
        assert result.total_runs == 1
        assert result.cost is not None and result.cost.period_usd == Decimal("1")

    async def test_own_scope_counts_only_the_callers_rows(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Own")
        colleague = await _user(db)
        db.add(
            OrganizationMember(
                id=uuid.uuid4(),
                organization_id=organization.id,
                user_id=colleague.id,
                role=OrgRoleName.MEMBER.value,
            )
        )
        agent = await _agent(db, organization, owner)
        await _run(db, organization=organization, agent=agent, started_at=START, user_id=owner.id)
        await _run(
            db, organization=organization, agent=agent, started_at=START, user_id=colleague.id
        )
        await _run(
            db, organization=organization, agent=agent, started_at=START, user_id=colleague.id
        )

        ctx = Principal(
            active_member_role=OrgRoleName.MEMBER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=colleague.id,
            organization_id=organization.id,
        )
        result = await StatsService(db).usage(
            ctx, scope="own", from_date=START.date(), to_date=END.date() - timedelta(days=1)
        )

        assert result.total_runs == 2

    async def test_active_users_ignores_anonymous_runs(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Anon")
        agent = await _agent(db, organization, owner)
        second = await _user(db)
        await _run(db, organization=organization, agent=agent, started_at=START, user_id=owner.id)
        await _run(db, organization=organization, agent=agent, started_at=START, user_id=second.id)
        # An embedded widget's visitor: a run with no subject is not a person.
        await _run(db, organization=organization, agent=agent, started_at=START, user_id=None)

        active = await agent_run_repo.count_distinct_users(
            db, organization_id=organization.id, start=START, end=END
        )

        assert active == 2


class TestGroupNarrowing:
    """A department's dashboard: the runs of the group's members, nobody else's."""

    async def _department(self, db) -> tuple[Organization, User, User, Group, Agent]:
        organization, owner = await _org_with_owner(db, "Dept")
        member = await _user(db)
        outsider = await _user(db)
        for person in (member, outsider):
            db.add(
                OrganizationMember(
                    id=uuid.uuid4(),
                    organization_id=organization.id,
                    user_id=person.id,
                    role=OrgRoleName.MEMBER.value,
                )
            )
        group = Group(id=uuid.uuid4(), organization_id=organization.id, name="Finance")
        db.add(group)
        await db.flush()
        db.add(GroupMember(id=uuid.uuid4(), group_id=group.id, user_id=member.id))
        await db.flush()
        agent = await _agent(db, organization, owner)
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            user_id=member.id,
            cost=Decimal("0.5"),
        )
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            user_id=outsider.id,
            cost=Decimal("2"),
        )
        # An anonymous widget visitor belongs to no group.
        await _run(db, organization=organization, agent=agent, started_at=START, user_id=None)
        return organization, owner, member, group, agent

    async def test_counts_only_the_members_runs_and_reaches_the_group(self, db) -> None:
        organization, owner, _member, group, _agent_ = await self._department(db)
        ctx = Principal(
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=owner.id,
            organization_id=organization.id,
        )

        result = await StatsService(db).usage(
            ctx, from_date=START.date(), to_date=END.date() - timedelta(days=1), group_id=group.id
        )

        assert result.total_runs == 1
        assert result.cost is not None and result.cost.period_usd == Decimal("0.5")
        # Active out of the group's one member, not the organization's three.
        assert result.active_users is not None
        assert (result.active_users.active, result.active_users.total_members) == (1, 1)

    async def test_the_grid_and_the_people_rows_follow_the_group(self, db) -> None:
        organization, owner, member, group, _agent_ = await self._department(db)
        ctx = Principal(
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=owner.id,
            organization_id=organization.id,
        )
        service = StatsService(db)
        window = {"from_date": START.date(), "to_date": END.date() - timedelta(days=1)}

        hours = await service.usage_by_hour(ctx, group_id=group.id, **window)
        people = await service.usage_by_user(ctx, group_id=group.id, limit=10, **window)

        assert sum(cell.runs for cell in hours.by_hour or []) == 1
        assert [row.user_id for row in people.by_user or []] == [member.id]

    async def test_refuses_another_organizations_group(self, db) -> None:
        organization, owner, *_ = await self._department(db)
        elsewhere, _ = await _org_with_owner(db, "Elsewhere")
        foreign = Group(id=uuid.uuid4(), organization_id=elsewhere.id, name="Theirs")
        db.add(foreign)
        await db.flush()
        ctx = Principal(
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=owner.id,
            organization_id=organization.id,
        )

        with pytest.raises(NotFoundError):
            await StatsService(db).usage(ctx, group_id=foreign.id)

    async def test_refuses_a_group_with_own_scope(self, db) -> None:
        organization, owner, _member, group, _agent_ = await self._department(db)
        ctx = Principal(
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=owner.id,
            organization_id=organization.id,
        )

        with pytest.raises(ValidationError):
            await StatsService(db).usage(ctx, scope="own", group_id=group.id)


class TestPendingApprovals:
    async def test_counts_the_callers_parked_runs_not_their_approvals(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Queue")
        agent = await _agent(db, organization, owner)
        colleague = await _user(db)
        parked = await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            user_id=owner.id,
            status=RunStatus.AWAITING_APPROVAL.value,
        )
        someone_elses = await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            user_id=colleague.id,
            status=RunStatus.AWAITING_APPROVAL.value,
        )
        # Two pending calls on one run are one stuck run, not two.
        for tool in ("send_email", "post_message"):
            db.add(
                ToolApproval(
                    id=uuid.uuid4(),
                    organization_id=organization.id,
                    run_id=parked.id,
                    agent_id=agent.id,
                    tool_id=tool,
                )
            )
        db.add(
            ToolApproval(
                id=uuid.uuid4(),
                organization_id=organization.id,
                run_id=parked.id,
                agent_id=agent.id,
                tool_id="run_sql",
                status=ApprovalStatus.APPROVED.value,
            )
        )
        db.add(
            ToolApproval(
                id=uuid.uuid4(),
                organization_id=organization.id,
                run_id=someone_elses.id,
                agent_id=agent.id,
                tool_id="send_email",
            )
        )
        await db.flush()

        count = await agent_run_repo.count_pending_approval_runs(
            db, organization_id=organization.id, user_id=owner.id
        )

        assert count == 1


class TestSurfacesAndCost:
    async def test_embed_and_mattermost_are_their_own_surface_rows(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Surfaces")
        agent = await _agent(db, organization, owner)
        for surface in (RunSurface.EMBED.value, RunSurface.MATTERMOST.value, RunSurface.WEB.value):
            await _run(
                db, organization=organization, agent=agent, started_at=START, surface=surface
            )

        breakdown = await agent_run_repo.window_breakdown(
            db, organization_id=organization.id, start=START, end=END
        )
        rows = {name: runs for _surface, name, runs in breakdown.by_surface}

        assert rows == {"embed": 1, "mattermost": 1, "web": 1}

    async def test_eval_traffic_is_billed_beside_production_and_counted_nowhere(self, db) -> None:
        """An eval run answering a dataset and the judge grading it are measurement:
        counted in, one eval of a hundred cases outweighs a week of people and the
        judge reads as the organization's most adopted agent."""
        organization, owner = await _org_with_owner(db, "Evals")
        agent = await _agent(db, organization, owner)
        judge = await _agent(db, organization, owner, slug="eval-judge")
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            duration_seconds=2,
            user_id=owner.id,
            cost=Decimal("1"),
        )
        for each in (agent, judge, judge):
            await _run(
                db,
                organization=organization,
                agent=each,
                started_at=START,
                duration_seconds=60,
                user_id=owner.id,
                surface=RunSurface.EVAL.value,
                cost=Decimal("0.25"),
            )
        await _run(
            db,
            organization=organization,
            agent=judge,
            started_at=START - timedelta(days=10),
            surface=RunSurface.EVAL.value,
            cost=Decimal("0.5"),
        )

        usage = await StatsService(db).usage(
            Principal(
                active_member_role=OrgRoleName.OWNER.value,
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.NONE
                if Execution.REQUEST
                in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
                else Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
                user_id=owner.id,
                organization_id=organization.id,
            ),
            from_date=START.date(),
            to_date=(END - timedelta(days=1)).date(),
        )

        assert usage.total_runs == 1
        assert [(row.name, row.runs) for row in usage.by_agent] == [("Support", 1)]
        assert {row.surface for row in usage.by_surface} == {"web"}
        assert usage.latency_ms.p95 == 2000
        assert usage.cost is not None
        assert usage.cost.model_usd == Decimal("1")
        assert usage.cost.eval_usd == Decimal("0.75")
        assert usage.cost.period_usd == Decimal("1.75")
        assert usage.cost.previous_period_usd == Decimal("0.5")

    async def test_the_platforms_improvers_are_billed_apart_from_evals(self, db) -> None:
        """They run on the eval surface like every system agent, but they improve agents
        and their knowledge rather than measuring them, so the bill names their cost on
        a line of its own - the judge and the case generator stay on the evals line."""
        organization, owner = await _org_with_owner(db, "Authoring")
        judge = await _agent(db, organization, owner, slug="eval-judge")
        judge.kind = "judge"
        generator = await _agent(db, organization, owner, slug="case-generator")
        generator.kind = "generator"
        improver = await _agent(db, organization, owner, slug="authoring-assistant")
        improver.kind = "improver"
        drafter = await _agent(db, organization, owner, slug="gap-drafter")
        drafter.kind = "drafter"
        classifier = await _agent(db, organization, owner, slug="gap-classifier")
        classifier.kind = "classifier"
        await db.flush()
        for each, cost in (
            (judge, "0.25"),
            (generator, "0.5"),
            (improver, "0.10"),
            (drafter, "0.05"),
            (classifier, "0.01"),
        ):
            await _run(
                db,
                organization=organization,
                agent=each,
                started_at=START,
                duration_seconds=60,
                user_id=owner.id,
                surface=RunSurface.EVAL.value,
                cost=Decimal(cost),
            )
        await _run(
            db,
            organization=organization,
            agent=improver,
            started_at=START - timedelta(days=10),
            surface=RunSurface.EVAL.value,
            cost=Decimal("0.5"),
        )

        usage = await StatsService(db).usage(
            Principal(
                active_member_role=OrgRoleName.OWNER.value,
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.NONE
                if Execution.REQUEST
                in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
                else Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
                user_id=owner.id,
                organization_id=organization.id,
            ),
            from_date=START.date(),
            to_date=(END - timedelta(days=1)).date(),
        )

        assert usage.total_runs == 0
        assert usage.cost is not None
        assert usage.cost.eval_usd == Decimal("0.75")
        assert usage.cost.authoring_usd == Decimal("0.16")
        assert usage.cost.period_usd == Decimal("0.91")
        assert usage.cost.previous_period_usd == Decimal("0.5")

    async def test_the_cost_window_sums_only_its_own_days(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Cost")
        agent = await _agent(db, organization, owner)
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            provider="anthropic",
            cost=Decimal("1.5"),
        )
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            provider="openai",
            cost=Decimal("0.5"),
        )
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START - timedelta(days=1),
            provider="anthropic",
            cost=Decimal("9"),
        )

        total = await agent_run_repo.sum_cost_window(
            db, organization_id=organization.id, start=START, end=END
        )
        by_provider = dict(
            await agent_run_repo.window_spend_by_provider(
                db, organization_id=organization.id, start=START, end=END
            )
        )

        assert total == Decimal("2")
        assert by_provider == {"anthropic": Decimal("1.5"), "openai": Decimal("0.5")}


class TestTheGroupingSetsBreakdown:
    """`window_breakdown` reads four slices from one scan (#949).

    The day bucket and the surface/status/model splits read the same window's
    same rows. One `GROUPING SETS` scan
    returns them together, and the risk that move introduces is the one these
    tests hold shut: a row's `NULL` in a column it is not grouped by must not be
    read as a slice of its own.
    """

    async def test_completed_runs_with_a_partial_reason_are_counted_apart(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Partial")
        agent = await _agent(db, organization, owner)
        for reason, status in [
            ("request_limit", RunStatus.COMPLETED.value),
            (None, RunStatus.COMPLETED.value),
            (None, RunStatus.FAILED.value),
        ]:
            await _run(
                db,
                organization=organization,
                agent=agent,
                started_at=START,
                status=status,
                partial_reason=reason,
            )

        breakdown = await agent_run_repo.window_breakdown(
            db, organization_id=organization.id, start=START, end=END
        )

        assert breakdown.partial_runs == 1
        assert [(day[1], day[2], day[4]) for day in breakdown.by_day] == [(3, 2, 1)]
        assert dict(breakdown.by_status) == {"completed": 2, "failed": 1}

    async def test_a_real_null_lands_in_its_own_slice_not_another(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Grouping")
        agent = await _agent(db, organization, owner)
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            surface=RunSurface.WEB.value,
            model_label=None,
            provider=None,
            cost=Decimal("0.30"),
        )
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            surface=RunSurface.EMBED.value,
            model_label="claude-sonnet-5",
            provider="anthropic",
            cost=Decimal("0.70"),
            tool_args_repaired=3,
            partial_reason="request_limit",
        )

        breakdown = await agent_run_repo.window_breakdown(
            db, organization_id=organization.id, start=START, end=END
        )

        # The run with a NULL model label is a model row, not a surface row that
        # happens to be missing its surface: GROUPING tells the two apart.
        assert {name: runs for _surface, name, runs in breakdown.by_surface} == {
            "web": 1,
            "embed": 1,
        }
        assert dict(breakdown.by_status) == {RunStatus.COMPLETED.value: 2}
        assert {
            (model, provider): (runs, repaired)
            for model, provider, runs, repaired in breakdown.by_model
        } == {
            (None, None): (1, 0),
            ("claude-sonnet-5", "anthropic"): (1, 3),
        }
        assert breakdown.by_day == [(START.date(), 2, 2, Decimal("1.00"), 1)]

    async def test_tied_counts_come_back_in_a_stable_label_order(self, db) -> None:
        """Two surfaces with the same run count are ordered by label, every run.

        The old per-dimension query broke ties in whatever order the scan
        produced; the one scan now sorts them by name, so a byte-identical caller
        reads the same order twice.
        """
        organization, owner = await _org_with_owner(db, "Ties")
        agent = await _agent(db, organization, owner)
        for surface in (RunSurface.WEB.value, RunSurface.EMBED.value, RunSurface.MATTERMOST.value):
            await _run(
                db, organization=organization, agent=agent, started_at=START, surface=surface
            )

        breakdown = await agent_run_repo.window_breakdown(
            db, organization_id=organization.id, start=START, end=END
        )

        # All three tie at one run, so the count leaves the order undecided and
        # the label decides it: embed, mattermost, web.
        assert breakdown.by_surface == [
            (RunSurface.EMBED.value, RunSurface.EMBED.value, 1),
            (RunSurface.MATTERMOST.value, RunSurface.MATTERMOST.value, 1),
            (RunSurface.WEB.value, RunSurface.WEB.value, 1),
        ]

    async def test_the_composed_response_reads_no_more_than_six_run_queries(
        self, db, engine
    ) -> None:
        """The acceptance criterion, and a guard on the next dimension added: the
        composed answer is window_aggregates, window_totals, window_breakdown,
        runs_by_agent, the timeline's runs_by_bin and window_spend_by_provider -
        six scans of `agent_runs`, not one per card. The timeline is its own scan
        because its step is chosen from the window's first run, which
        window_aggregates reads; the providers' because only a bill holds the
        delegated rows, evals and platform work."""
        organization, owner = await _org_with_owner(db, "Budget")
        agent = await _agent(db, organization, owner)
        await _run(
            db, organization=organization, agent=agent, started_at=START, provider="anthropic"
        )

        run_queries: list[str] = []

        def record(conn, cursor, statement, parameters, context, executemany) -> None:
            if "agent_runs" in statement.lower():
                run_queries.append(statement)

        event.listen(engine.sync_engine, "before_cursor_execute", record)
        try:
            await StatsService(db).usage(
                Principal(
                    active_member_role=OrgRoleName.OWNER.value,
                    account_is_app_admin=False,
                    execution=Execution.REQUEST,
                    credential=Credential.NONE
                    if Execution.REQUEST
                    in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
                    else Credential.SESSION,
                    impersonator_id=None,
                    key_scopes=None,
                    deployment_admin_granted=False,
                    user_id=owner.id,
                    organization_id=organization.id,
                ),
                scope="org",
            )
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", record)

        assert len(run_queries) == 6, run_queries


class TestScopedRatings:
    async def _rated_conversation(
        self,
        db,
        *,
        organization: Organization,
        owner_id: uuid.UUID | None,
        rater: User,
        rating: int,
        rated_at: datetime,
    ) -> None:
        conversation = Conversation(
            id=uuid.uuid4(), organization_id=organization.id, user_id=owner_id, title="Chat"
        )
        db.add(conversation)
        await db.flush()
        message = Message(
            id=uuid.uuid4(), conversation_id=conversation.id, role="assistant", content="answer"
        )
        db.add(message)
        await db.flush()
        db.add(
            MessageRating(
                id=uuid.uuid4(),
                message_id=message.id,
                user_id=rater.id,
                rating=rating,
                created_at=rated_at,
            )
        )
        await db.flush()

    async def test_a_rating_in_another_organizations_conversation_is_excluded(self, db) -> None:
        home, home_owner = await _org_with_owner(db, "HomeRatings")
        other, other_owner = await _org_with_owner(db, "OtherRatings")
        in_window = START + timedelta(days=1)
        await self._rated_conversation(
            db,
            organization=home,
            owner_id=home_owner.id,
            rater=home_owner,
            rating=1,
            rated_at=in_window,
        )
        # Owned by the home owner but living in the other tenant - the case an
        # owner-keyed query would leak.
        await self._rated_conversation(
            db,
            organization=other,
            owner_id=home_owner.id,
            rater=home_owner,
            rating=-1,
            rated_at=in_window,
        )

        ctx = Principal(
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=home_owner.id,
            organization_id=home.id,
        )
        result = await StatsService(db).ratings_summary(
            ctx, from_date=START.date(), to_date=END.date() - timedelta(days=1)
        )

        assert (result.total_ratings, result.like_count, result.dislike_count) == (1, 1, 0)

    async def test_own_scope_sees_only_the_callers_conversations(self, db) -> None:
        organization, owner = await _org_with_owner(db, "OwnRatings")
        colleague = await _user(db)
        db.add(
            OrganizationMember(
                id=uuid.uuid4(),
                organization_id=organization.id,
                user_id=colleague.id,
                role=OrgRoleName.MEMBER.value,
            )
        )
        in_window = START + timedelta(days=1)
        await self._rated_conversation(
            db,
            organization=organization,
            owner_id=colleague.id,
            rater=colleague,
            rating=1,
            rated_at=in_window,
        )
        await self._rated_conversation(
            db,
            organization=organization,
            owner_id=owner.id,
            rater=owner,
            rating=-1,
            rated_at=in_window,
        )

        ctx = Principal(
            active_member_role=OrgRoleName.MEMBER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=colleague.id,
            organization_id=organization.id,
        )
        result = await StatsService(db).ratings_summary(
            ctx, scope="own", from_date=START.date(), to_date=END.date() - timedelta(days=1)
        )

        assert (result.total_ratings, result.like_count) == (1, 1)
        assert result.ratings_by_day == [
            {"date": in_window.date().isoformat(), "likes": 1, "dislikes": 0}
        ]

    async def test_a_rating_outside_the_window_is_not_counted(self, db) -> None:
        organization, owner = await _org_with_owner(db, "WindowRatings")
        await self._rated_conversation(
            db,
            organization=organization,
            owner_id=owner.id,
            rater=owner,
            rating=1,
            rated_at=END + timedelta(days=1),
        )

        ctx = Principal(
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=owner.id,
            organization_id=organization.id,
        )
        result = await StatsService(db).ratings_summary(
            ctx, from_date=START.date(), to_date=END.date() - timedelta(days=1)
        )

        assert result.total_ratings == 0
        assert result.ratings_by_day == []


class TestVersionRows:
    async def _version(self, db, agent: Agent, number: int) -> AgentVersion:
        version = AgentVersion(
            id=uuid.uuid4(),
            agent_id=agent.id,
            organization_id=agent.organization_id,
            version=number,
            spec={"name": agent.name},
        )
        db.add(version)
        await db.flush()
        return version

    async def test_each_version_aggregates_its_own_runs(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Versions")
        agent = await _agent(db, organization, owner)
        v1 = await self._version(db, agent, 1)
        v2 = await self._version(db, agent, 2)

        for duration, status in ((2, RunStatus.COMPLETED.value), (4, RunStatus.FAILED.value)):
            run = await _run(
                db,
                organization=organization,
                agent=agent,
                started_at=START,
                duration_seconds=duration,
                status=status,
            )
            run.agent_version_id = v1.id
        for _ in range(3):
            run = await _run(
                db,
                organization=organization,
                agent=agent,
                started_at=START,
                duration_seconds=1,
            )
            run.agent_version_id = v2.id
        # A run whose version was deleted afterwards: the id SET-NULLed.
        await _run(db, organization=organization, agent=agent, started_at=START)
        # Evals - of a draft (no version) and of v2 - test the agent rather than
        # use it, and must land in neither bucket.
        await _run(db, organization=organization, agent=agent, started_at=START, surface="eval")
        tested = await _run(
            db, organization=organization, agent=agent, started_at=START, surface="eval"
        )
        tested.agent_version_id = v2.id
        await db.flush()

        rows = await agent_run_repo.usage_by_version(
            db, organization_id=organization.id, agent_id=agent.id, start=START, end=END
        )

        assert [(row[1], row[2], row[3]) for row in rows] == [
            (None, 1, 1),  # the deleted version's run, completed
            (1, 2, 1),  # v1: two runs, one completed
            (2, 3, 3),  # v2: three runs, all completed
        ]
        v1_row = rows[1]
        assert v1_row[5] is not None and round(v1_row[5]) == 3900  # p95 of [2000, 4000]

    async def test_ratings_land_on_the_version_that_produced_the_words(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Rated")
        agent = await _agent(db, organization, owner)
        v1 = await self._version(db, agent, 1)
        v2 = await self._version(db, agent, 2)
        rater = await _user(db)
        conversation = Conversation(
            id=uuid.uuid4(), organization_id=organization.id, user_id=owner.id, title="Chat"
        )
        db.add(conversation)
        await db.flush()

        def message(version_id):
            row = Message(
                id=uuid.uuid4(),
                conversation_id=conversation.id,
                role="assistant",
                content="answer",
                agent_id=agent.id,
                agent_version_id=version_id,
            )
            db.add(row)
            return row

        liked = message(v2.id)
        disliked = message(v2.id)
        old_version = message(v1.id)
        await db.flush()
        in_window = START + timedelta(days=1)
        for row, rating in ((liked, 1), (disliked, -1), (old_version, 1)):
            db.add(
                MessageRating(
                    id=uuid.uuid4(),
                    message_id=row.id,
                    user_id=rater.id,
                    rating=rating,
                    created_at=in_window,
                )
            )
        await db.flush()

        counts = await message_rating_repo.rating_counts_by_version(
            db, version_ids=[v1.id, v2.id], start=START, end=END
        )

        assert counts == {v1.id: (1, 1), v2.id: (1, 2)}

    async def test_the_service_composes_rows_with_their_ratings(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Composed")
        agent = await _agent(db, organization, owner)
        v1 = await self._version(db, agent, 1)
        run = await _run(
            db, organization=organization, agent=agent, started_at=START, duration_seconds=2
        )
        run.agent_version_id = v1.id
        await db.flush()

        ctx = Principal(
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=owner.id,
            organization_id=organization.id,
        )
        result = await StatsService(db).usage_by_version(
            ctx,
            agent_id=agent.id,
            from_date=START.date(),
            to_date=END.date() - timedelta(days=1),
        )

        assert result.agent_id == agent.id
        assert result.total_runs is None
        assert result.by_version is not None and len(result.by_version) == 1
        row = result.by_version[0]
        assert (row.version, row.runs, row.completed_runs) == (1, 1, 1)
        assert row.p95_ms == 2000
        assert (row.like_count, row.rating_count) == (0, 0)


class TestPersonRows:
    async def test_people_rank_by_runs_and_carry_what_they_cost(self, db) -> None:
        organization, owner = await _org_with_owner(db, "People")
        agent = await _agent(db, organization, owner)
        busy, quiet = await _user(db), await _user(db)

        for _ in range(3):
            await _run(
                db,
                organization=organization,
                agent=agent,
                started_at=START,
                user_id=busy.id,
                cost=Decimal("1.50"),
            )
        await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START + timedelta(days=2),
            user_id=quiet.id,
            cost=Decimal("0.25"),
        )

        people = await agent_run_repo.usage_by_user(
            db, organization_id=organization.id, start=START, end=END, limit=10
        )

        assert [(row.user_id, row.runs, row.cost_usd) for row in people.rows] == [
            (busy.id, 3, Decimal("4.50")),
            (quiet.id, 1, Decimal("0.25")),
        ]
        assert people.rows[1].last_run_at == START + timedelta(days=2)

    async def test_a_run_with_nobody_behind_it_names_nobody(self, db) -> None:
        """The same rows COUNT(DISTINCT user_id) skips - the two must agree."""
        organization, owner = await _org_with_owner(db, "Anonymous")
        agent = await _agent(db, organization, owner)
        person = await _user(db)
        await _run(db, organization=organization, agent=agent, started_at=START, user_id=person.id)
        await _run(db, organization=organization, agent=agent, started_at=START, user_id=None)

        people = await agent_run_repo.usage_by_user(
            db, organization_id=organization.id, start=START, end=END, limit=10
        )
        active = await agent_run_repo.count_distinct_users(
            db, organization_id=organization.id, start=START, end=END
        )

        assert [row.user_id for row in people.rows] == [person.id]
        assert active == len(people.rows)

    async def test_the_limit_keeps_the_busiest_not_an_arbitrary_page(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Limited")
        agent = await _agent(db, organization, owner)
        members = [await _user(db) for _ in range(4)]
        for index, person in enumerate(members):
            for _ in range(index + 1):
                await _run(
                    db,
                    organization=organization,
                    agent=agent,
                    started_at=START,
                    user_id=person.id,
                )

        people = await agent_run_repo.usage_by_user(
            db, organization_id=organization.id, start=START, end=END, limit=2
        )

        assert [(row.user_id, row.runs) for row in people.rows] == [
            (members[3].id, 4),
            (members[2].id, 3),
        ]

    async def test_another_organizations_people_are_not_named(self, db) -> None:
        mine, my_owner = await _org_with_owner(db, "Mine")
        theirs, their_owner = await _org_with_owner(db, "Theirs")
        my_agent = await _agent(db, mine, my_owner)
        their_agent = await _agent(db, theirs, their_owner)
        shared_person = await _user(db)
        await _run(
            db, organization=mine, agent=my_agent, started_at=START, user_id=shared_person.id
        )
        for _ in range(9):
            await _run(
                db,
                organization=theirs,
                agent=their_agent,
                started_at=START,
                user_id=shared_person.id,
            )

        people = await agent_run_repo.usage_by_user(
            db, organization_id=mine.id, start=START, end=END, limit=10
        )

        assert [(row.user_id, row.runs) for row in people.rows] == [(shared_person.id, 1)]

    async def test_own_scope_answers_with_the_callers_single_row(self, db) -> None:
        organization, owner = await _org_with_owner(db, "OwnRow")
        agent = await _agent(db, organization, owner)
        someone_else = await _user(db)
        await _run(db, organization=organization, agent=agent, started_at=START, user_id=owner.id)
        for _ in range(5):
            await _run(
                db,
                organization=organization,
                agent=agent,
                started_at=START,
                user_id=someone_else.id,
            )

        ctx = Principal(
            active_member_role=OrgRoleName.MEMBER.value,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.NONE
            if Execution.REQUEST
            in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
            else Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            user_id=owner.id,
            organization_id=organization.id,
        )
        result = await StatsService(db).usage_by_user(
            ctx,
            scope="own",
            from_date=START.date(),
            to_date=END.date() - timedelta(days=1),
            limit=10,
        )

        assert result.by_user is not None
        assert [(row.user_id, row.runs) for row in result.by_user] == [(owner.id, 1)]
        assert result.total_runs is None


class TestDelegationsAndDoubleCounting:
    """Which side of `include_delegations` each dashboard aggregate takes.

    A delegated run's tokens are already inside its parent's row, so an
    aggregate that counts both bills one run twice - the failure that is
    invisible in a mocked test, because it is a property of the predicate and
    not of the arithmetic above it.
    """

    async def _parent_and_child(
        self, db, organization, agent, child_agent, *, user_id, cost, child_cost
    ):
        parent = await _run(
            db,
            organization=organization,
            agent=agent,
            started_at=START,
            duration_seconds=10,
            user_id=user_id,
            cost=cost,
        )
        child = await _run(
            db,
            organization=organization,
            agent=child_agent,
            started_at=START,
            duration_seconds=1,
            user_id=user_id,
            cost=child_cost,
        )
        child.parent_run_id = parent.id
        await db.flush()
        return parent, child

    async def test_the_period_cost_does_not_bill_a_delegation_twice(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Billing")
        agent = await _agent(db, organization, owner)
        delegate = await _agent(db, organization, owner, slug="researcher")
        await self._parent_and_child(
            db,
            organization,
            agent,
            delegate,
            user_id=owner.id,
            cost=Decimal("1.00"),
            child_cost=Decimal("0.40"),
        )

        total = await agent_run_repo.sum_cost_window(
            db, organization_id=organization.id, start=START, end=END
        )
        by_provider = await agent_run_repo.window_spend_by_provider(
            db, organization_id=organization.id, start=START, end=END
        )

        # The parent's 1.00 already contains the child's 0.40.
        assert total == Decimal("1.00")
        assert sum(cost for _, cost in by_provider) == Decimal("1.00")

    async def test_a_delegation_is_not_a_second_run_a_second_person_or_a_second_arrival(
        self, db
    ) -> None:
        organization, owner = await _org_with_owner(db, "Counting")
        agent = await _agent(db, organization, owner)
        delegate = await _agent(db, organization, owner, slug="researcher")
        await self._parent_and_child(
            db,
            organization,
            agent,
            delegate,
            user_id=owner.id,
            cost=Decimal("1.00"),
            child_cost=Decimal("0.40"),
        )

        assert (
            await agent_run_repo.count_runs(
                db, organization_id=organization.id, start=START, end=END
            )
        ) == 1
        assert (
            await agent_run_repo.count_distinct_users(
                db, organization_id=organization.id, start=START, end=END
            )
        ) == 1
        surfaces = (
            await agent_run_repo.window_breakdown(
                db, organization_id=organization.id, start=START, end=END
            )
        ).by_surface
        assert surfaces == [(RunSurface.WEB.value, RunSurface.WEB.value, 1)]
        people = await agent_run_repo.usage_by_user(
            db, organization_id=organization.id, start=START, end=END, limit=10
        )
        assert [(row.user_id, row.runs) for row in people.rows] == [(owner.id, 1)]

    async def test_the_status_split_still_sums_to_the_total(self, db) -> None:
        """The donut's invariant, which a half-applied filter would break."""
        organization, owner = await _org_with_owner(db, "Donut")
        agent = await _agent(db, organization, owner)
        delegate = await _agent(db, organization, owner, slug="researcher")
        await self._parent_and_child(
            db,
            organization,
            agent,
            delegate,
            user_id=owner.id,
            cost=Decimal("1.00"),
            child_cost=Decimal("0.40"),
        )

        total = await agent_run_repo.count_runs(
            db, organization_id=organization.id, start=START, end=END
        )
        statuses = (
            await agent_run_repo.window_breakdown(
                db, organization_id=organization.id, start=START, end=END
            )
        ).by_status

        assert sum(count for _, count in statuses) == total

    async def test_latency_measures_what_the_person_waited_not_the_delegate(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Latency2")
        agent = await _agent(db, organization, owner)
        delegate = await _agent(db, organization, owner, slug="researcher")
        await self._parent_and_child(
            db,
            organization,
            agent,
            delegate,
            user_id=owner.id,
            cost=Decimal("1.00"),
            child_cost=Decimal("0.40"),
        )

        p50, _ = await agent_run_repo.latency_percentiles_ms(
            db, organization_id=organization.id, start=START, end=END
        )

        # The parent's ten seconds, not a median pulled down by the child's one.
        assert p50 == 10000.0

    async def test_a_delegate_only_agent_is_not_reported_as_forgotten(self, db) -> None:
        """The one block that counts delegations, and the reason it does.

        Excluded, this agent has no row, and the adoption card names every
        published agent without one as forgotten and offers to archive it.
        """
        organization, owner = await _org_with_owner(db, "Adoption")
        agent = await _agent(db, organization, owner)
        delegate = await _agent(db, organization, owner, slug="researcher")
        await self._parent_and_child(
            db,
            organization,
            agent,
            delegate,
            user_id=owner.id,
            cost=Decimal("1.00"),
            child_cost=Decimal("0.40"),
        )

        rows = await agent_run_repo.runs_by_agent(
            db, organization_id=organization.id, start=START, end=END
        )

        assert {row[0] for row in rows} == {agent.id, delegate.id}

    async def test_a_delegate_only_agent_can_still_compare_its_versions(self, db) -> None:
        organization, owner = await _org_with_owner(db, "Versions2")
        parent_agent = await _agent(db, organization, owner)
        delegate = await _agent(db, organization, owner, slug="researcher")
        version = AgentVersion(
            id=uuid.uuid4(),
            agent_id=delegate.id,
            organization_id=organization.id,
            version=1,
            spec={"name": delegate.name},
        )
        db.add(version)
        await db.flush()
        _, child = await self._parent_and_child(
            db,
            organization,
            parent_agent,
            delegate,
            user_id=owner.id,
            cost=Decimal("1.00"),
            child_cost=Decimal("0.40"),
        )
        child.agent_version_id = version.id
        await db.flush()

        rows = await agent_run_repo.usage_by_version(
            db, organization_id=organization.id, agent_id=delegate.id, start=START, end=END
        )

        assert [(row[1], row[2]) for row in rows] == [(1, 1)]

        asked = await _run(
            db, organization=organization, agent=delegate, started_at=START, cost=Decimal("0.10")
        )
        asked.agent_version_id = version.id
        await db.flush()
        for include, runs, cost in ((True, 2, "0.25"), (False, 1, "0.10")):
            ((_, number, counted, _, _, _, average),) = await agent_run_repo.usage_by_version(
                db,
                organization_id=organization.id,
                agent_id=delegate.id,
                start=START,
                end=END,
                include_delegations=include,
            )
            assert (number, counted, average) == (1, runs, Decimal(cost))

    async def test_a_deleted_parent_makes_its_child_count(self, db) -> None:
        """`ondelete=SET NULL`: the cost is no longer inside anything."""
        organization, owner = await _org_with_owner(db, "Orphaned")
        agent = await _agent(db, organization, owner)
        delegate = await _agent(db, organization, owner, slug="researcher")
        parent, _ = await self._parent_and_child(
            db,
            organization,
            agent,
            delegate,
            user_id=owner.id,
            cost=Decimal("1.00"),
            child_cost=Decimal("0.40"),
        )

        await db.delete(parent)
        await db.flush()

        total = await agent_run_repo.sum_cost_window(
            db, organization_id=organization.id, start=START, end=END
        )
        assert total == Decimal("0.40")
