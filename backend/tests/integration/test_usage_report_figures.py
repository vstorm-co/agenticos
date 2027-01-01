"""The usage reports against a real Postgres: the dashboard's runs, the budget's money."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec, AlertAudience, AlertSpec, NotificationSpec
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.notification import Notification
from app.db.models.organization import Organization
from app.db.models.user import User
from app.services.notifications import NotificationService
from app.services.spend import organization_spend_since
from app.services.stats import StatsService
from tests.integration.virtual_table_support import ctx_for, make_org, make_user

pytestmark = pytest.mark.anyio

START = datetime(2026, 12, 14, tzinfo=UTC)
END = START + timedelta(days=7)


async def _agent(db: AsyncSession, org: Organization, owner: User, name: str) -> Agent:
    agent = Agent(
        organization_id=org.id,
        owner_user_id=owner.id,
        name=name,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
    )
    db.add(agent)
    await db.flush()
    return agent


async def _run(
    db: AsyncSession,
    agent: Agent,
    cost: str,
    *,
    surface: RunSurface = RunSurface.WEB,
    parent: AgentRun | None = None,
    started_at: datetime = START,
) -> AgentRun:
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=agent.organization_id,
        agent_id=agent.id,
        status=RunStatus.COMPLETED.value,
        surface=surface.value,
        parent_run_id=None if parent is None else parent.id,
        cost_usd=Decimal(cost),
        started_at=started_at,
    )
    db.add(run)
    await db.flush()
    return run


async def _figures(db: AsyncSession) -> dict[str, str]:
    notice = (await db.scalars(select(Notification))).one()
    context = notice.render_context or {}
    return {key: context[key] for key in ("runs", "agents", "total")}


async def test_the_organizations_report_counts_what_its_dashboard_counts(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    helper = await _agent(db, org, owner, "Helper")
    judge = await _agent(db, org, owner, "Judge")
    other = await make_org(db, owner=owner)
    stranger = await _agent(db, other, owner, "Stranger")
    for _ in range(2):
        await _run(db, helper, "1")
    for _ in range(5):
        await _run(db, judge, "0.10", surface=RunSurface.EVAL)
    await _run(db, helper, "7", started_at=END)
    await _run(db, helper, "7", started_at=START - timedelta(microseconds=1))
    await _run(db, stranger, "9")

    assert await NotificationService(db).usage_report(org.id, period="weekly", window_start=END)

    figures = await _figures(db)
    dashboard = await StatsService(db).usage(
        ctx_for(owner, org), from_date=START.date(), to_date=(END - timedelta(days=1)).date()
    )
    assert figures == {"runs": "2", "agents": "1", "total": "2.50"}
    assert int(figures["runs"]) == dashboard.total_runs
    assert int(figures["agents"]) == len(dashboard.by_agent)
    assert dashboard.cost is not None
    assert (
        Decimal(figures["total"])
        == dashboard.cost.period_usd
        == await organization_spend_since(db, org.id, START, until=END)
    )


async def test_an_agents_report_leaves_evals_out_and_keeps_its_delegated_runs(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    lead = await _agent(db, org, owner, "Lead")
    researcher = await _agent(db, org, owner, "Researcher")
    asked = await _run(db, lead, "3")
    await _run(db, researcher, "1", parent=asked)
    await _run(db, researcher, "0.50")
    await _run(db, researcher, "0.25", surface=RunSurface.EVAL)
    spec = AgentSpec(
        name="Researcher",
        notifications=NotificationSpec(usage=AlertSpec(enabled=True, to=[AlertAudience.OWNER])),
    )

    assert await NotificationService(db).agent_usage_report(
        researcher, spec, period="weekly", window_start=END
    )

    assert await _figures(db) == {"runs": "2", "agents": "Researcher", "total": "1.75"}
