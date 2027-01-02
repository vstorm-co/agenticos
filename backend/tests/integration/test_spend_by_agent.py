"""The Spend tab's per-agent rows, against Postgres.

Three cost figures per agent, deliberately, and the whole point of the test is that
they are *different numbers under different names*: the window's share, top-level
only, so no run is billed twice; the part of that share that was platform work; and
the agent's own calendar month, delegated rows included, because that is what its cap
is a cap on. The same word over two different sums is the defect this shape exists to
avoid.

Only a real database can answer any of it: the row is one query with two filtered
aggregates, a join for the name and a JSONB path for the cap, and a mocked session
will report all four as whatever it was told to.
"""

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.permissions import OrgRoleName
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.services.agent_runner import AgentRunnerService
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.run_export import RunExportService

pytestmark = pytest.mark.anyio


async def _org(db) -> tuple[Organization, User]:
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
    db.add(
        OrganizationMember(id=uuid.uuid4(), organization_id=org.id, user_id=owner.id, role="owner")
    )
    await db.flush()
    return org, owner


async def _agent(db, org: Organization, *, name: str, cap: float | None = None) -> Agent:
    """An agent, published, with a cap in its spec when it sets one."""
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=org.id,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        name=name,
        draft_spec={},
    )
    db.add(agent)
    await db.flush()
    spec: dict[str, object] = {"name": name}
    if cap is not None:
        spec["budget"] = {"monthly_usd": cap}
    version = AgentVersion(
        id=uuid.uuid4(),
        organization_id=org.id,
        agent_id=agent.id,
        version=1,
        spec=spec,
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    return agent


async def _run(db, org: Organization, agent: Agent, *, cost: str, **overrides) -> AgentRun:
    row: dict[str, object] = {
        "id": uuid.uuid4(),
        "organization_id": org.id,
        "agent_id": agent.id,
        "status": RunStatus.COMPLETED.value,
        "surface": RunSurface.API.value,
        "started_at": datetime.now(UTC),
        "cost_usd": Decimal(cost),
        "cost_is_partial": False,
    }
    row.update(overrides)
    run = AgentRun(**row)
    db.add(run)
    await db.flush()
    return run


def _ctx(org: Organization, user: User) -> Principal:
    return Principal(
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.NONE
        if Execution.REQUEST in (Execution.JOB, Execution.TRIGGER_FIRE, Execution.WORKFLOW_DISPATCH)
        else Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        user_id=user.id,
        organization_id=org.id,
    )


async def _rows(db, org: Organization, user: User, **kwargs) -> dict[str, object]:
    rows = await AgentRunnerService(db).spend_by_agent(
        _ctx(org, user), since=kwargs.pop("since", datetime.now(UTC) - timedelta(days=30)), **kwargs
    )
    return {row.agent_name: row for row in rows}


class TestWhatARowSays:
    async def test_the_agent_is_named_rather_than_identified_by_its_model(self, db) -> None:
        """`CostByAgent` carried no name, so the tab listed *model labels* where a
        reader expects an agent - and grouped one agent on two models into two
        rows. One row per agent, with the name on it."""
        org, owner = await _org(db)
        agent = await _agent(db, org, name="Billing clerk")
        await _run(db, org, agent, cost="1.00", model_label="gpt-4.1")
        await _run(db, org, agent, cost="0.50", model_label="claude-sonnet-4-5")

        rows = await _rows(db, org, owner)

        assert set(rows) == {"Billing clerk"}
        assert rows["Billing clerk"].cost_usd == Decimal("1.50")
        assert rows["Billing clerk"].run_count == 2

    async def test_the_agents_own_picture_and_colour_come_with_it(self, db) -> None:
        org, owner = await _org(db)
        pictured = await _agent(db, org, name="Pictured")
        pictured.avatar_url = "avatars/pictured.png"
        coloured = await _agent(db, org, name="Coloured")
        coloured.avatar_color = 4
        plain = await _agent(db, org, name="Plain")
        for agent in (pictured, coloured, plain):
            await _run(db, org, agent, cost="1.00", cache_busts=1)
        faces = {"Pictured": (True, None), "Coloured": (False, 4), "Plain": (False, None)}

        rows = await _rows(db, org, owner)
        collapses = await AgentRunnerService(db).cache_collapses(
            _ctx(org, owner), since=datetime.now(UTC) - timedelta(days=30)
        )

        assert {
            name: (row.agent_has_avatar, row.agent_avatar_color) for name, row in rows.items()
        } == faces
        assert {row[1]: row[8:] for row in collapses} == faces

    async def test_the_cap_comes_off_the_published_spec(self, db) -> None:
        org, owner = await _org(db)
        capped = await _agent(db, org, name="Capped", cap=50.0)
        await _run(db, org, capped, cost="1.00")

        rows = await _rows(db, org, owner)

        assert rows["Capped"].monthly_cap_usd == Decimal("50.0")

    async def test_an_agent_that_sets_no_cap_has_none_rather_than_zero(self, db) -> None:
        """Zero would render as a ceiling already breached by the first run."""
        org, owner = await _org(db)
        uncapped = await _agent(db, org, name="Uncapped")
        await _run(db, org, uncapped, cost="1.00")

        rows = await _rows(db, org, owner)

        assert rows["Uncapped"].monthly_cap_usd is None

    async def test_how_many_runs_could_not_be_priced(self, db) -> None:
        """The cost is a floor by exactly that many runs. "3 of 40 could not be
        priced" is actionable; a bare figure with a plus sign is not."""
        org, owner = await _org(db)
        agent = await _agent(db, org, name="Clerk")
        await _run(db, org, agent, cost="1.00")
        await _run(db, org, agent, cost="0.00", cost_is_partial=True)

        rows = await _rows(db, org, owner)

        assert (rows["Clerk"].run_count, rows["Clerk"].partial_run_count) == (2, 1)


class TestTheTwoFiguresAreDifferentQuestions:
    async def test_the_window_column_excludes_delegations_so_it_sums_to_the_bill(self, db) -> None:
        org, owner = await _org(db)
        orchestrator = await _agent(db, org, name="Orchestrator")
        researcher = await _agent(db, org, name="Researcher")
        parent = await _run(db, org, orchestrator, cost="1.00")
        await _run(db, org, researcher, cost="0.40", parent_run_id=parent.id)

        rows = await _rows(db, org, owner)

        assert rows["Orchestrator"].cost_usd == Decimal("1.00")
        # The delegate's window column is zero: its money is inside the parent's,
        # and a column that showed both would total $1.40 for $1.00 of work.
        assert rows["Researcher"].cost_usd == Decimal("0.00")
        assert sum(row.cost_usd for row in rows.values()) == Decimal("1.00")

    async def test_platform_work_handed_on_stays_with_the_agent_that_handed_it_on(self, db) -> None:
        """On the delegate's row as well, it would be more than that row's whole cost."""
        org, owner = await _org(db)
        orchestrator = await _agent(db, org, name="Orchestrator")
        researcher = await _agent(db, org, name="Researcher")
        platform = RunSurface.FOLLOW_UPS.value
        parent = await _run(db, org, orchestrator, cost="1.00", surface=platform)
        await _run(db, org, researcher, cost="0.40", surface=platform, parent_run_id=parent.id)

        rows = await _rows(db, org, owner)

        assert rows["Orchestrator"].background_usd == Decimal("1.00")
        delegate = rows["Researcher"]
        assert (delegate.background_usd, delegate.background_run_count) == (0, 0)

    async def test_the_month_column_includes_them_because_a_cap_is_a_cap_on_them(self, db) -> None:
        """A delegate's rows are the only record of what it itself did, and its own
        cap is a cap on exactly that. Excluded, an agent used only as somebody's
        delegate reads as having spent nothing next to a cap it has exhausted."""
        org, owner = await _org(db)
        orchestrator = await _agent(db, org, name="Orchestrator")
        researcher = await _agent(db, org, name="Researcher", cap=10.0)
        parent = await _run(db, org, orchestrator, cost="1.00")
        await _run(db, org, researcher, cost="0.40", parent_run_id=parent.id)

        rows = await _rows(db, org, owner)

        assert rows["Researcher"].month_to_date_usd == Decimal("0.40")
        assert rows["Researcher"].monthly_cap_usd == Decimal("10.0")

    async def test_the_month_column_keeps_platform_work_because_the_cap_counts_it(self, db) -> None:
        """Without it the row would show room under a cap that already stops the agent."""
        org, owner = await _org(db)
        agent = await _agent(db, org, name="Clerk", cap=10.0)
        await _run(db, org, agent, cost="1.00")
        await _run(db, org, agent, cost="0.30", surface=RunSurface.FOLLOW_UPS.value)

        rows = await _rows(db, org, owner)

        held_to = await AgentRunnerService(db).monthly_spend(_ctx(org, owner), agent_id=agent.id)
        assert rows["Clerk"].background_usd == Decimal("0.30")
        assert rows["Clerk"].month_to_date_usd == held_to == Decimal("1.30")

    async def test_the_month_column_ignores_the_window_it_was_asked_for(self, db) -> None:
        """A cap is monthly. Measured against a rolling seven days it would read as
        20% used on the day the cap was actually reached."""
        org, owner = await _org(db)
        agent = await _agent(db, org, name="Clerk", cap=100.0)
        await _run(db, org, agent, cost="2.00", started_at=datetime.now(UTC))

        rows = await _rows(db, org, owner, since=datetime.now(UTC) + timedelta(days=1))

        # Outside the window asked for, so the window column is zero - and the
        # month column still sees it, because the month is not the window.
        assert rows["Clerk"].cost_usd == Decimal("0.00")
        assert rows["Clerk"].month_to_date_usd == Decimal("2.00")

    async def test_platform_work_outside_the_window_is_in_the_month_alone(self, db) -> None:
        org, owner = await _org(db)
        agent = await _agent(db, org, name="Clerk", cap=10.0)
        await _run(db, org, agent, cost="0.30", surface=RunSurface.FOLLOW_UPS.value)
        now = datetime.now(UTC)

        later = await _rows(db, org, owner, since=now + timedelta(days=1))
        earlier = await _rows(
            db, org, owner, since=now - timedelta(days=7), until=now - timedelta(days=1)
        )

        for rows in (later, earlier):
            assert (rows["Clerk"].background_usd, rows["Clerk"].background_run_count) == (0, 0)
            assert rows["Clerk"].month_to_date_usd == Decimal("0.30")


class TestTheWindowAndTheTenant:
    async def test_a_run_outside_the_window_is_not_in_the_column(self, db) -> None:
        org, owner = await _org(db)
        agent = await _agent(db, org, name="Clerk")
        await _run(db, org, agent, cost="5.00", started_at=datetime.now(UTC) - timedelta(days=400))
        await _run(db, org, agent, cost="1.00")

        rows = await _rows(db, org, owner, since=datetime.now(UTC) - timedelta(days=7))

        assert rows["Clerk"].cost_usd == Decimal("1.00")

    async def test_an_upper_bound_closes_the_window_at_both_ends(self, db) -> None:
        org, owner = await _org(db)
        agent = await _agent(db, org, name="Clerk")
        await _run(db, org, agent, cost="1.00", started_at=datetime.now(UTC))

        rows = await _rows(
            db,
            org,
            owner,
            since=datetime.now(UTC) - timedelta(days=7),
            until=datetime.now(UTC) - timedelta(days=1),
        )

        assert rows["Clerk"].cost_usd == Decimal("0.00")

    async def test_an_agent_whose_only_runs_predate_the_window_is_absent(self, db) -> None:
        """The `or_` precedence guard. An agent with one run long before the
        window and before this month must not appear at all - not as a $0.00 row.
        With the window's clauses spread into the `or_` rather than `and`-ed, the
        `started_at <= until` disjunct admits almost every historical row, so this
        agent leaked in with its cost filtered to zero: a name on the bill for an
        agent that did nothing in the period the bill is for."""
        org, owner = await _org(db)
        ancient = await _agent(db, org, name="Ancient")
        await _run(
            db, org, ancient, cost="4.00", started_at=datetime.now(UTC) - timedelta(days=400)
        )

        rows = await _rows(
            db,
            org,
            owner,
            since=datetime.now(UTC) - timedelta(days=7),
            until=datetime.now(UTC) - timedelta(days=1),
        )

        assert "Ancient" not in rows

    async def test_the_file_has_no_row_for_an_agent_with_nothing_in_the_window(self, db) -> None:
        """The screen keeps that agent for its month and its cap, which the file leaves off."""
        org, owner = await _org(db)
        busy = await _agent(db, org, name="Busy", cap=10.0)
        idle = await _agent(db, org, name="Idle", cap=10.0)
        now = datetime.now(UTC)
        await _run(db, org, busy, cost="2.00", started_at=now - timedelta(days=3))
        await _run(db, org, idle, cost="1.00", started_at=now)
        window = {"since": now - timedelta(days=7), "until": now - timedelta(days=1)}

        file = await RunExportService(db).export_spend(_ctx(org, owner), **window)

        on_screen = (await _rows(db, org, owner, **window))["Idle"]
        assert (on_screen.cost_usd, on_screen.month_to_date_usd) == (0, Decimal("1.00"))
        exported = list(csv.DictReader(io.StringIO(file.content)))
        assert [(row["agent_name"], row["cost_usd"]) for row in exported] == [("Busy", "2.000000")]

    @pytest.mark.security
    async def test_another_tenants_agent_is_absent_entirely(self, db) -> None:
        mine, me = await _org(db)
        theirs, _them = await _org(db)
        my_agent = await _agent(db, mine, name="Mine")
        their_agent = await _agent(db, theirs, name="Theirs")
        await _run(db, mine, my_agent, cost="1.00")
        await _run(db, theirs, their_agent, cost="9.00")

        rows = await _rows(db, mine, me)

        assert set(rows) == {"Mine"}


class TestPromptCacheCollapses:
    """Busts and expiries per agent and model, beside the cost they explain (#2109)."""

    async def test_counted_per_agent_and_model_most_busts_first(self, db) -> None:
        org, owner = await _org(db)
        clerk = await _agent(db, org, name="Billing clerk")
        scout = await _agent(db, org, name="Scout")
        for _ in range(2):
            await _run(
                db,
                org,
                clerk,
                cost="0.10",
                model_label="claude-sonnet-4-5",
                cache_busts=2,
                cache_missed_tokens=9000,
            )
        await _run(
            db,
            org,
            clerk,
            cost="0.10",
            model_label="gpt-4.1",
            cache_expiries=1,
            cache_missed_tokens=500,
        )
        await _run(db, org, scout, cost="0.10", model_label="gpt-4.1", cache_busts=1)
        # A run whose cache held is not a row, and nor is one outside the window.
        await _run(db, org, scout, cost="0.10", model_label="claude-sonnet-4-5")
        await _run(
            db,
            org,
            scout,
            cost="0.10",
            model_label="claude-sonnet-4-5",
            cache_busts=9,
            started_at=datetime.now(UTC) - timedelta(days=60),
        )
        # Another organization's busts are not this one's.
        other, _ = await _org(db)
        await _run(db, other, await _agent(db, other, name="Elsewhere"), cost="0", cache_busts=5)

        rows = await AgentRunnerService(db).cache_collapses(
            _ctx(org, owner), since=datetime.now(UTC) - timedelta(days=30)
        )

        assert [(row[1], row[3], row[4], row[5], row[6], row[7]) for row in rows] == [
            ("Billing clerk", "claude-sonnet-4-5", 4, 0, 18000, 2),
            ("Scout", "gpt-4.1", 1, 0, 0, 1),
            ("Billing clerk", "gpt-4.1", 0, 1, 500, 1),
        ]
