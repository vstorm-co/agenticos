"""Platform work is never use, and its cost never goes missing.

`platform_work` and `own_use` sort every run the dashboards read, so both are asked
here of real rows: one of each kind a writer makes, then the figures built from them.
"""

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent, AgentKind, AgentVersion
from app.db.models.agent_run import (
    AgentRun,
    PlatformWorkKind,
    ProactiveWork,
    RunSource,
    RunStatus,
    RunSurface,
)
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_last_read import ConversationLastRead
from app.db.models.group import Group, GroupMember
from app.db.models.ingestion_spend import IngestionSpend
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import agent_presence_repo, agent_run_repo
from app.repositories import table_column_fill as fill_repo
from app.repositories.agent_run import RunFilter, RunFilters, RunsLeftOut
from app.schemas.stats import UsageStats
from app.services.agent_presence import AgentPresenceService
from app.services.agent_runner import AgentRunnerService
from app.services.run_export import RunExportService
from app.services.spend import organization_spend_since
from app.services.stats import StatsService
from tests.integration.virtual_table_support import ctx_for, make_org, make_user

pytestmark = pytest.mark.anyio

FIRST, LAST = date(2026, 12, 14), date(2026, 12, 20)
START = datetime(2026, 12, 14, tzinfo=UTC)
END = START + timedelta(days=7)
DAY = timedelta(days=1)
WAITING = (RunStatus.AWAITING_APPROVAL, RunStatus.AWAITING_ANSWER)
UNDER_WAY = (RunStatus.RUNNING, *WAITING)


async def _agent(
    db: AsyncSession, org: Organization, owner: User, *, kind: AgentKind = AgentKind.AGENT
) -> Agent:
    name = f"agent-{uuid.uuid4().hex[:8]}"
    agent = Agent(
        organization_id=org.id, owner_user_id=owner.id, name=name, slug=name, kind=kind.value
    )
    db.add(agent)
    await db.flush()
    return agent


async def _run(
    db: AsyncSession,
    agent: Agent,
    user: User | None,
    cost: str = "0",
    *,
    surface: RunSurface = RunSurface.WEB,
    at: datetime = START,
    seconds: int = 1,
    provider: str = "openai",
    status: RunStatus = RunStatus.COMPLETED,
    **marks: object,
) -> AgentRun:
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=agent.organization_id,
        agent_id=agent.id,
        user_id=None if user is None else user.id,
        surface=surface.value,
        status=status.value,
        cost_usd=Decimal(cost),
        provider=provider,
        model_label="Default",
        created_at=at,
        started_at=at,
        ended_at=None if status in UNDER_WAY else at + timedelta(seconds=seconds),
        **marks,
    )
    db.add(run)
    await db.flush()
    return run


def _routine(kind: str = "trigger") -> dict[str, object]:
    return {"routine_kind": kind, "routine_origin_id": uuid.uuid4(), "routine_policy": {}}


LOOK = {"surface": RunSurface.PROACTIVE, "system_role": "daily_briefing"}
MEMORY = {"surface": RunSurface.PROACTIVE, "system_role": "memory_maintenance"}
CHANNEL_CHECK = {
    "surface": RunSurface.PROACTIVE,
    "system_role": "channel_decision",
    "initiated_by_publisher_fallback": True,
}
CHANNEL_REPLY = {"surface": RunSurface.PROACTIVE, "initiated_by_publisher_fallback": True}
FOLLOW_UPS = {"surface": RunSurface.FOLLOW_UPS}
WATCH = {"surface": RunSurface.PROACTIVE, **_routine("watch")}
EMPTY_CHECK = {**WATCH, "found_nothing": True}
TRIED = {"surface": RunSurface.WORKFLOW, "workflow_started_by_person": True, "is_test": True}

PLATFORM, OWN, AGENTS = "platform work", "somebody's own use", "an agent's unattended work"
MEASURED = "a measurement of an agent or a step"


def _kinds() -> list[tuple[str, dict[str, object], str]]:
    """One run of every sort a writer makes, and whose work it is."""
    asked = [
        surface
        for surface in RunSurface
        if surface
        not in {
            RunSurface.SCHEDULE,
            RunSurface.TABLE,
            RunSurface.WORKFLOW,
            RunSurface.EVAL,
            RunSurface.PROACTIVE,
            RunSurface.FOLLOW_UPS,
        }
    ]
    workflow = {"surface": RunSurface.WORKFLOW}
    return [
        *((f"asked on {surface}", {"surface": surface}, OWN) for surface in asked),
        ("a personal look", LOOK, PLATFORM),
        ("memory upkeep", MEMORY, PLATFORM),
        ("a run with no role and no marker", {"surface": RunSurface.PROACTIVE}, PLATFORM),
        ("follow-ups", FOLLOW_UPS, PLATFORM),
        (
            "follow-ups for a widget's visitor",
            {**FOLLOW_UPS, "initiated_by_publisher_fallback": True},
            PLATFORM,
        ),
        ("whether a channel wants an answer", CHANNEL_CHECK, PLATFORM),
        ("a watch that found nothing", EMPTY_CHECK, PLATFORM),
        ("a reply in a watched channel", CHANNEL_REPLY, AGENTS),
        ("a watch", WATCH, AGENTS),
        ("a routine", {"surface": RunSurface.SCHEDULE, **_routine()}, AGENTS),
        ("a table column", {"surface": RunSurface.TABLE}, AGENTS),
        ("an eval", {"surface": RunSurface.EVAL}, MEASURED),
        ("a workflow by hand", {**workflow, "workflow_started_by_person": True}, OWN),
        ("a triggered workflow", {**workflow, "workflow_started_by_person": False}, AGENTS),
        ("a workflow with no history", workflow, AGENTS),
        ("a step tried on its cases", TRIED, MEASURED),
        ("a widget's visitor", {"surface": RunSurface.EMBED} | _stand_in(), AGENTS),
        ("a routine delivered on the web", {"surface": RunSurface.WEB, **_routine()}, AGENTS),
    ]


def _stand_in() -> dict[str, object]:
    return {"initiated_by_publisher_fallback": True}


CALLED = {
    "a personal look": ProactiveWork.PLATFORM_WORK,
    "memory upkeep": ProactiveWork.PLATFORM_WORK,
    "a run with no role and no marker": ProactiveWork.PLATFORM_WORK,
    "whether a channel wants an answer": ProactiveWork.PLATFORM_WORK,
    "a reply in a watched channel": ProactiveWork.CHANNEL_REPLY,
    "a watch": ProactiveWork.WATCH_CHECK,
    "a watch that found nothing": ProactiveWork.WATCH_CHECK,
}


async def _one_of_each(db: AsyncSession, agent: Agent, owner: User) -> dict[uuid.UUID, str]:
    """A run of every sort and what the console calls it, in one organization."""
    return {
        (await _run(db, agent, owner, "0.10", **marks)).id: CALLED.get(name, str(marks["surface"]))
        for name, marks, _whose in _kinds()
    }


@pytest.mark.parametrize(
    ("marks", "whose"),
    [
        *(pytest.param(marks, whose, id=name) for name, marks, whose in _kinds()),
        pytest.param({"is_test": True}, OWN, id="a test in the Builder"),
    ],
)
async def test_every_sort_of_run_is_somebodys_work(
    db: AsyncSession, marks: dict[str, object], whose: str
) -> None:
    owner = await make_user(db)
    agent = await _agent(db, await make_org(db, owner=owner), owner)
    run = await _run(db, agent, owner, **marks)

    sorted_as = await db.execute(
        select(
            agent_run_repo.platform_work(),
            agent_run_repo.own_use(),
            agent_run_repo.measurement(),
        ).where(AgentRun.id == run.id)
    )

    assert sorted_as.one() == (whose == PLATFORM, whose == OWN, whose == MEASURED)


async def test_a_watch_that_delegates_is_the_agents_work_all_the_way_down(
    db: AsyncSession,
) -> None:
    """The delegate's row keeps the surface and loses the watch, and is still not the platform's."""
    owner = await make_user(db)
    agent = await _agent(db, await make_org(db, owner=owner), owner)
    watch = await _run(db, agent, owner, surface=RunSurface.PROACTIVE, **_routine("watch"))
    await _run(db, agent, owner, surface=RunSurface.PROACTIVE, parent_run_id=watch.id)

    platform = await db.scalars(select(AgentRun.id).where(agent_run_repo.platform_work()))

    assert list(platform) == []


async def test_a_run_is_called_what_it_was_and_found_by_that_name(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    called = await _one_of_each(db, await _agent(db, org, owner), owner)

    runs = await db.scalars(
        select(AgentRun)
        .where(AgentRun.organization_id == org.id)
        .execution_options(populate_existing=True)
    )
    found = {
        name: set(await _listed(db, org, RunFilters(surface=name)))
        for name in (*RunSurface, *ProactiveWork)
    }

    assert {run.id: run.surface_name for run in runs} == called
    proactive = found.pop(RunSurface.PROACTIVE)
    assert found == {name: {run for run, call in called.items() if call == name} for name in found}
    assert proactive == set().union(*(found[work] for work in ProactiveWork))


@pytest.mark.parametrize(
    ("marks", "name"),
    [
        pytest.param(_routine("watch"), ProactiveWork.WATCH_CHECK, id="a watch"),
        pytest.param(_stand_in(), ProactiveWork.CHANNEL_REPLY, id="a channel reply"),
    ],
)
async def test_a_delegate_is_called_what_the_run_it_worked_for_is(
    db: AsyncSession, marks: dict[str, object], name: ProactiveWork
) -> None:
    """Its row keeps the surface and the stand-in, and not that a watch had started it."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    run = await _run(db, agent, owner, surface=RunSurface.PROACTIVE, **marks)
    kept = {field: value for field, value in marks.items() if not field.startswith("routine_")}
    delegate = await _run(
        db, agent, owner, surface=RunSurface.PROACTIVE, parent_run_id=run.id, **kept
    )

    listed = await _listed(db, org, RunFilters(surface=name), include_delegations=True)

    assert set(listed) == {run.id, delegate.id}


async def test_each_place_runs_come_from_opens_the_runs_it_counted(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    called = await _one_of_each(db, await _agent(db, org, owner), owner)

    usage = await _usage(db, owner, org)

    assert usage.by_surface is not None
    opened = {
        place.surface_name: await _listed(
            db,
            org,
            RunFilters(surface=place.surface_name, source=RunSource.CONVERSATION),
        )
        for place in usage.by_surface
    }
    assert {name: len(runs) for name, runs in opened.items()} == {
        place.surface_name: place.runs for place in usage.by_surface
    }
    assert {called[run] for runs in opened.values() for run in runs} == set(opened)
    assert {
        place.surface_name: place.runs
        for place in usage.by_surface
        if place.surface == RunSurface.PROACTIVE
    } == {ProactiveWork.WATCH_CHECK: 1, ProactiveWork.CHANNEL_REPLY: 1}


async def _usage(db: AsyncSession, user: User, org: Organization, **asked: object) -> UsageStats:
    return await StatsService(db).usage(ctx_for(user, org), from_date=FIRST, to_date=LAST, **asked)


def _parts(usage: UsageStats) -> Decimal:
    cost = usage.cost
    assert cost is not None
    return (
        cost.model_usd
        + cost.eval_usd
        + cost.authoring_usd
        + cost.background_usd
        + cost.ingestion_usd
    )


async def test_an_organization_nobody_used_has_no_runs_and_its_whole_cost(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    for marks in (LOOK, MEMORY, FOLLOW_UPS, CHANNEL_CHECK, EMPTY_CHECK):
        await _run(db, agent, owner, "0.25", **marks)

    usage = await _usage(db, owner, org)

    assert usage.total_runs == 0
    assert usage.active_users is not None and usage.active_users.active == 0
    assert usage.latency_ms is not None
    assert (usage.latency_ms.p50, usage.latency_ms.p95) == (None, None)
    assert (usage.by_surface, usage.by_status, usage.by_model, usage.by_agent) == ([], [], [], [])
    assert usage.cost is not None
    assert (usage.cost.model_usd, usage.cost.background_usd) == (Decimal(0), Decimal("1.25"))
    assert usage.cost.period_usd == Decimal("1.25")
    assert await agent_run_repo.runs_by_hour(db, organization_id=org.id, start=START, end=END) == []


async def test_the_parts_of_a_bill_add_up_to_what_the_budget_is_held_to(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    improver = await _agent(db, org, owner, kind=AgentKind.IMPROVER)
    chat = await _run(db, agent, owner, "1.00")
    await _run(db, agent, owner, "0.40", parent_run_id=chat.id)
    await _run(db, agent, owner, "0.20", surface=RunSurface.EVAL)
    await _run(db, improver, owner, "0.10", surface=RunSurface.EVAL)
    await _run(db, agent, owner, "0.05", **FOLLOW_UPS)
    await _run(db, agent, owner, "0.04", **EMPTY_CHECK)
    await _run(db, agent, owner, "0.03", **CHANNEL_REPLY)
    db.add(
        IngestionSpend(
            id=uuid.uuid4(),
            organization_id=org.id,
            model="text-embedding-3-small",
            cost_usd=Decimal("0.02"),
            created_at=START,
        )
    )
    await db.flush()

    usage = await _usage(db, owner, org)

    assert usage.cost is not None
    assert (usage.cost.model_usd, usage.cost.background_usd) == (Decimal("1.03"), Decimal("0.09"))
    assert usage.cost.period_usd == _parts(usage) == Decimal("1.44")
    assert usage.cost.period_usd == await organization_spend_since(db, org.id, START, until=END)


async def test_an_agents_bill_says_how_much_of_it_was_platform_work(db: AsyncSession) -> None:
    """A part of the whole, not an addition: the rows still add up to what the budget holds."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent, helper = await _agent(db, org, owner), await _agent(db, org, owner)
    for _name, marks, _whose in _kinds():
        await _run(db, agent, owner, "0.10", **marks)
    await _run(
        db, agent, owner, "0.10", surface=RunSurface.PROACTIVE, status=RunStatus.AWAITING_APPROVAL
    )
    await _run(db, agent, owner, "0.20", cost_is_partial=True, **LOOK)
    chat = await _run(db, agent, owner, "1.00", cost_is_partial=True)
    await _run(db, helper, owner, "0.40", parent_run_id=chat.id)
    await _run(db, agent, owner, "0.80", at=START - DAY, **LOOK)

    rows = await agent_run_repo.spend_by_agent(
        db, organization_id=org.id, since=START, until=END, month_since=START
    )

    platform = sum(whose == PLATFORM for _name, _marks, whose in _kinds())
    by_agent = {row.agent_id: row for row in rows}
    whole, delegate = by_agent[agent.id], by_agent[helper.id]
    assert (whole.run_count, whole.background_run_count) == (len(_kinds()) + 3, platform + 2)
    assert whole.background_usd == Decimal("0.10") * (platform + 1) + Decimal("0.20")
    assert (whole.partial_run_count, whole.background_partial_run_count) == (2, 1)
    assert (delegate.background_usd, delegate.background_run_count) == (Decimal(0), 0)
    assert sum(row.cost_usd for row in rows) == await organization_spend_since(
        db, org.id, START, until=END
    )


async def _in_group(db: AsyncSession, org: Organization, name: str, *people: User) -> Group:
    group = Group(id=uuid.uuid4(), organization_id=org.id, name=name)
    db.add(group)
    await db.flush()
    db.add_all(GroupMember(id=uuid.uuid4(), group_id=group.id, user_id=one.id) for one in people)
    await db.flush()
    return group


@pytest.mark.parametrize("days", [7, 30])
@pytest.mark.parametrize("whose", ["everybody", "Finance", "Sales"])
async def test_platform_work_by_kind_adds_up_to_every_other_figure_of_it(
    db: AsyncSession, whose: str, days: int
) -> None:
    """The rows are the platform work of the agents' rows, the people's rows and the
    dashboard, and each kind opens as many runs as its row counts."""
    owner, member, seller = [await make_user(db) for _ in range(3)]
    org = await make_org(db, owner=owner)
    agent, helper = await _agent(db, org, owner), await _agent(db, org, owner)
    groups = {
        "Finance": await _in_group(db, org, "Finance", owner, member),
        "Sales": await _in_group(db, org, "Sales", seller),
    }
    since, cents = END - timedelta(days=days), 0
    for at in (START, END - 20 * DAY, END - 40 * DAY):
        for _name, marks, _whose in _kinds():
            for person in (owner, member, seller):
                cents += 1
                await _run(db, agent, person, f"{cents / 100}", at=at, **marks)
        await _run(db, helper, member, "0.05", at=at, cost_is_partial=True, **MEMORY)
        await _run(
            db, agent, member, "0.07", at=at, surface=RunSurface.PROACTIVE, system_role="retired"
        )
        await _run(
            db,
            agent,
            seller,
            "0.09",
            at=at,
            surface=RunSurface.PROACTIVE,
            status=RunStatus.AWAITING_APPROVAL,
        )
    elsewhere = await make_org(db, owner=owner)
    await _run(db, await _agent(db, elsewhere, owner), owner, "9.00", **LOOK)
    group_id = None if whose == "everybody" else groups[whose].id

    rows = await agent_run_repo.spend_by_platform_work(
        db, organization_id=org.id, since=since, until=END, group_id=group_id
    )

    agents = await agent_run_repo.spend_by_agent(
        db, organization_id=org.id, since=since, until=END, month_since=None, group_id=group_id
    )
    window = {"from_date": since.date(), "to_date": LAST, "group_id": group_id}
    stats = StatsService(db)
    dashboard = await stats.usage(ctx_for(owner, org), **window)
    people = await stats.usage_by_user(ctx_for(owner, org), limit=100, **window)
    whole = sum(cost for _kind, cost, _runs, _unpriced in rows)
    assert {kind for kind, *_rest in rows} == set(PlatformWorkKind)
    assert [cost for _kind, cost, *_rest in rows] == sorted((row[1] for row in rows), reverse=True)
    assert whole == sum(row.background_usd for row in agents)
    assert dashboard.cost is not None and whole == dashboard.cost.background_usd
    assert whole == sum(person.background_usd for person in people.by_user)
    assert sum(runs for _kind, _cost, runs, _unpriced in rows) == sum(
        row.background_run_count for row in agents
    )
    assert sum(unpriced for *_rest, unpriced in rows) == sum(
        row.background_partial_run_count for row in agents
    )
    for kind, cost, runs, _unpriced in rows:
        opened = await _listed(
            db,
            org,
            RunFilters(
                source=RunSource.PLATFORM_WORK,
                platform_work_kind=kind,
                started_from=since,
                started_to=END,
                group_id=group_id,
            ),
        )
        assert (len(opened), sum(opened.values())) == (runs, cost)


async def test_each_kind_of_platform_work_holds_its_own_runs(db: AsyncSession) -> None:
    """A run nobody named falls under the last one, and no agent's own work is in any."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    sort_of = {(await _run(db, agent, owner, **marks)).id: name for name, marks, _whose in _kinds()}

    held = {
        kind: {sort_of[run] for run in await _listed(db, org, RunFilters(platform_work_kind=kind))}
        for kind in PlatformWorkKind
    }

    assert held == {
        PlatformWorkKind.DAILY_BRIEFING: {"a personal look"},
        PlatformWorkKind.MEMORY_MAINTENANCE: {"memory upkeep"},
        PlatformWorkKind.CHANNEL_DECISION: {"whether a channel wants an answer"},
        PlatformWorkKind.FOLLOW_UPS: {"follow-ups", "follow-ups for a widget's visitor"},
        PlatformWorkKind.WATCH_CHECK: {"a watch that found nothing"},
        PlatformWorkKind.OTHER: {"a run with no role and no marker"},
    }


async def test_providers_keys_and_days_split_a_bill_with_platform_work_in_it(
    db: AsyncSession,
) -> None:
    """None of these three names it, so leaving it out would be money nobody can find."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    await _run(db, agent, owner, "1.00")
    await _run(db, agent, owner, "0.25", **LOOK)

    by_provider = await agent_run_repo.spend_by_provider(
        db, organization_id=org.id, since=START, until=END
    )
    by_key = await agent_run_repo.spend_by_key(db, organization_id=org.id, since=START, until=END)
    by_day = await agent_run_repo.spend_by_day(db, organization_id=org.id, since=START, until=END)

    whole = Decimal("1.25")
    assert by_provider == [("openai", whole, 2)]
    assert by_key == [(None, None, whole, 2)]
    assert by_day == [(FIRST, whole, 2)]
    assert await organization_spend_since(db, org.id, START, until=END) == whole


async def test_the_change_against_the_window_before_compares_two_whole_bills(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    await _run(db, agent, owner, "1.00")
    await _run(db, agent, owner, "0.50", at=START - DAY)
    await _run(db, agent, owner, "0.25", at=START - DAY, **LOOK)

    usage = await _usage(db, owner, org)

    assert usage.previous_total_runs == 1
    assert usage.cost is not None and usage.cost.previous_period_usd == Decimal("0.75")


async def test_somebody_last_used_an_agent_when_they_did_not_when_one_worked_for_them(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    asked = await _run(db, agent, owner, "1.00", at=START + DAY)
    await _run(db, agent, owner, "0.30", at=END - DAY, surface=RunSurface.SCHEDULE, **_routine())
    await _run(db, agent, owner, "0.10", at=END - timedelta(hours=1), **LOOK)

    usage = await StatsService(db).usage_by_user(
        ctx_for(owner, org), from_date=FIRST, to_date=LAST, limit=10
    )

    assert usage.by_user is not None
    (person,) = usage.by_user
    assert (person.runs, person.last_run_at) == (1, asked.started_at)
    assert (person.cost_usd, person.background_usd) == (Decimal("1.30"), Decimal("0.10"))
    assert usage.people_without_use is not None
    assert (usage.people_without_use.people, usage.people_without_use.cost_usd) == (0, Decimal(0))


async def test_people_who_only_cost_money_come_last_and_are_counted_past_the_limit(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    away = [await make_user(db) for _ in range(2)]
    await _run(db, agent, away[0], "0.10", **LOOK)
    await _run(db, agent, away[1], "0.20", surface=RunSurface.SCHEDULE, **_routine())
    await _run(db, agent, owner, "1.00")

    people = await agent_run_repo.usage_by_user(
        db, organization_id=org.id, start=START, end=END, limit=1
    )
    everybody = await agent_run_repo.usage_by_user(
        db, organization_id=org.id, start=START, end=END, limit=10
    )

    assert [row.user_id for row in people.rows] == [owner.id]
    assert (people.idle_people, people.idle_cost_usd) == (2, Decimal("0.30"))
    assert everybody.rows[0].user_id == owner.id
    assert {(row.user_id, row.runs, row.last_run_at) for row in everybody.rows[1:]} == {
        (person.id, 0, None) for person in away
    }


async def test_a_free_model_working_for_somebody_leaves_nothing_to_list(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    await _run(db, agent, await make_user(db), "0", **LOOK)
    await _run(db, agent, owner, "0")

    people = await agent_run_repo.usage_by_user(
        db, organization_id=org.id, start=START, end=END, limit=10
    )

    assert [row.user_id for row in people.rows] == [owner.id]
    assert people.idle_people == 0


async def test_a_routine_on_a_free_model_lists_the_person_it_ran_for(db: AsyncSession) -> None:
    """Listed for the automatic run, and not among the people who cost money."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    away = await make_user(db)
    await _run(db, agent, away, "0", surface=RunSurface.SCHEDULE, **_routine())

    people = await agent_run_repo.usage_by_user(
        db, organization_id=org.id, start=START, end=END, limit=10
    )

    (row,) = people.rows
    assert (row.user_id, row.runs, row.automatic_runs) == (away.id, 0, 1)
    assert (row.last_run_at, people.idle_people, people.idle_cost_usd) == (None, 0, Decimal(0))


async def test_a_person_is_counted_active_for_what_they_did_themselves(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    routine_only, publisher, starter = [await make_user(db) for _ in range(3)]
    await _run(db, agent, routine_only, surface=RunSurface.SCHEDULE, **_routine())
    await _run(db, agent, publisher, surface=RunSurface.EMBED, **_stand_in())
    await _run(db, agent, starter, surface=RunSurface.WORKFLOW, workflow_started_by_person=True)

    usage = await _usage(db, owner, org)
    active = await agent_run_repo.count_distinct_users(
        db, organization_id=org.id, start=START, end=END
    )

    assert usage.active_users is not None
    assert usage.active_users.active == active == 1
    # An organization's count is the work its agents did, whoever set it off.
    assert usage.total_runs == 3


async def test_one_persons_counts_are_their_own_and_their_costs_are_all_of_them(
    db: AsyncSession,
) -> None:
    """A day only a routine worked costs money and holds no run of the person's."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    await _run(db, agent, owner, "1.00", at=START + DAY, seconds=2)
    routine = {"surface": RunSurface.SCHEDULE, "provider": "anthropic", **_routine()}
    await _run(db, agent, owner, "0.40", at=START, seconds=90, **routine)
    where = RunFilter(user_id=owner.id)
    window = {"organization_id": org.id, "start": START, "end": END, "where": where}

    usage = await _usage(db, owner, org, user_id=owner.id)
    breakdown = await agent_run_repo.window_breakdown(db, **window)

    assert usage.total_runs == 1 == await agent_run_repo.count_runs(db, **window)
    assert usage.cost is not None and usage.cost.model_usd == Decimal("1.40")
    assert await agent_run_repo.window_spend_by_provider(db, **window) == [
        ("openai", Decimal("1.00")),
        ("anthropic", Decimal("0.40")),
    ]
    assert [(day.runs, day.cost_usd) for day in (usage.by_day or [])[:2]] == [
        (0, Decimal("0.40")),
        (1, Decimal("1.00")),
    ]
    assert breakdown.by_surface == [("web", "web", 1)]
    assert breakdown.by_status == [("completed", 1)]
    assert [(label, runs) for label, _provider, runs, _repaired in breakdown.by_model] == [
        ("Default", 1)
    ]
    assert await agent_run_repo.latency_percentiles_ms(db, **window) == (2000.0, 2000.0)
    assert await agent_run_repo.runs_by_agent(db, **window) == [(agent.id, agent.name, 1)]
    assert sum(runs for _day, _hour, runs in await agent_run_repo.runs_by_hour(db, **window)) == 1


async def test_a_department_reads_its_members_and_another_organization_reads_nothing(
    db: AsyncSession,
) -> None:
    owner, member = await make_user(db), await make_user(db)
    org, elsewhere = await make_org(db, owner=owner), await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    group = Group(id=uuid.uuid4(), organization_id=org.id, name="Finance")
    db.add(group)
    await db.flush()
    db.add(GroupMember(id=uuid.uuid4(), group_id=group.id, user_id=member.id))
    await _run(db, agent, member, "1.00")
    await _run(db, agent, member, "0.20", **LOOK)
    await _run(db, agent, owner, "5.00", **LOOK)

    department = await _usage(db, owner, org, group_id=group.id)
    foreign = await _usage(db, owner, elsewhere)
    mine = await StatsService(db).usage(
        ctx_for(member, org, role="member"), scope="own", from_date=FIRST, to_date=LAST
    )

    assert department.cost is not None and mine.cost is not None and foreign.cost is not None
    assert (department.total_runs, department.cost.background_usd) == (1, Decimal("0.20"))
    assert (mine.total_runs, mine.cost.background_usd) == (1, Decimal("0.20"))
    assert (foreign.total_runs, foreign.cost.period_usd) == (0, Decimal(0))


async def test_a_version_is_compared_on_its_own_runs(db: AsyncSession) -> None:
    """A reply in a watched channel runs on instructions of its own, not on a deleted version."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    version = AgentVersion(
        id=uuid.uuid4(), organization_id=org.id, agent_id=agent.id, version=1, spec={"name": "A"}
    )
    db.add(version)
    await db.flush()
    await _run(db, agent, owner, agent_version_id=version.id)
    await _run(db, agent, owner, **CHANNEL_REPLY)
    await _run(db, agent, owner, **LOOK)

    rows = await agent_run_repo.usage_by_version(
        db, organization_id=org.id, agent_id=agent.id, start=START, end=END
    )

    assert [(row[0], row[2]) for row in rows] == [(version.id, 1)]


async def test_a_test_of_a_draft_is_not_a_deleted_version(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    kept, deleted = [
        AgentVersion(
            id=uuid.uuid4(),
            organization_id=org.id,
            agent_id=agent.id,
            version=number,
            spec={"name": "A"},
        )
        for number in (1, 2)
    ]
    db.add_all([kept, deleted])
    await db.flush()
    await _run(db, agent, owner, is_test=True, test_spec={"name": "A"})
    await _run(db, agent, owner, agent_version_id=kept.id)

    async def versions() -> list[tuple[uuid.UUID | None, int]]:
        rows = await agent_run_repo.usage_by_version(
            db, organization_id=org.id, agent_id=agent.id, start=START, end=END
        )
        return [(row[0], row[2]) for row in rows]

    assert await versions() == [(kept.id, 1)]

    await _run(db, agent, owner, agent_version_id=deleted.id, test_spec=None)
    await _run(db, agent, owner, agent_version_id=deleted.id, is_test=True)
    await db.delete(deleted)
    await db.flush()

    assert await versions() == [(None, 2), (kept.id, 1)]


async def test_trying_a_steps_cases_costs_what_an_eval_does_and_is_nobodys_use(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent, specialist = [await _agent(db, org, owner) for _ in range(2)]
    step = await _run(
        db, agent, owner, "0.10", surface=RunSurface.WORKFLOW, workflow_started_by_person=True
    )
    tries = [await _run(db, agent, owner, "0.20", seconds=60, **TRIED) for _ in range(2)]
    delegate = await _run(db, specialist, owner, "0.05", parent_run_id=tries[0].id, **TRIED)
    window = {"organization_id": org.id, "start": START, "end": END}

    usage = await _usage(db, owner, org)
    totals = await agent_run_repo.window_totals(db, **window)
    people = await agent_run_repo.usage_by_user(db, **window, limit=10)
    used = await agent_run_repo.runs_by_agent(db, **window)
    listed = {
        source: await _listed(db, org, RunFilters(source=source), include_delegations=True)
        for source in RunSource
    }

    assert usage.cost is not None and usage.active_users is not None
    assert (usage.total_runs, usage.active_users.active) == (1, 1)
    assert (usage.cost.model_usd, usage.cost.eval_usd) == (Decimal("0.10"), Decimal("0.40"))
    assert _parts(usage) == usage.cost.period_usd == Decimal("0.50")
    assert usage.latency_ms is not None and usage.latency_ms.p95 == 1000.0
    assert totals[:3] == (1, Decimal("0.10"), Decimal("0.40"))
    assert [(row.runs, row.cost_usd) for row in people.rows] == [(1, Decimal("0.10"))]
    assert used == [(agent.id, agent.name, 1)]
    assert set(listed[RunSource.CONVERSATION]) == {step.id}
    assert set(listed[RunSource.EVALUATION]) == {tries[0].id, tries[1].id, delegate.id}
    assert listed[RunSource.SYSTEM] == {}


async def test_a_specialist_an_agent_called_in_is_used_by_nobody_but_worked_all_the_same(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    lead, specialist = [await _agent(db, org, owner) for _ in range(2)]
    version = AgentVersion(
        id=uuid.uuid4(),
        organization_id=org.id,
        agent_id=specialist.id,
        version=1,
        spec={"name": "A"},
    )
    db.add(version)
    chat = await _run(db, lead, owner)
    step = await _run(db, lead, owner, surface=RunSurface.WORKFLOW, workflow_started_by_person=True)
    for asked in (chat, step):
        await _run(
            db,
            specialist,
            owner,
            surface=RunSurface(asked.surface),
            workflow_started_by_person=asked.workflow_started_by_person,
            parent_run_id=asked.id,
            agent_version_id=version.id,
        )
    window = {"organization_id": org.id, "start": START, "end": END}
    own = {**window, "where": RunFilter(user_id=owner.id)}

    worked = await agent_run_repo.runs_by_agent(db, **window)
    used = await agent_run_repo.runs_by_agent(db, **own)
    versions = await agent_run_repo.usage_by_version(db, agent_id=specialist.id, **window)

    assert {agent: runs for agent, _name, runs in worked} == {lead.id: 2, specialist.id: 2}
    assert [(agent, runs) for agent, _name, runs in used] == [(lead.id, 2)]
    assert [(row[0], row[2]) for row in versions] == [(version.id, 2)]
    assert await agent_run_repo.usage_by_version(db, agent_id=specialist.id, **own) == []


async def _listed(
    db: AsyncSession, org: Organization, filters: RunFilters, **asked: object
) -> dict[uuid.UUID, Decimal]:
    """What each run of a history cost, by its id."""
    runs, total = await agent_run_repo.list_runs(
        db, organization_id=org.id, filters=filters, limit=100, **asked
    )
    assert total == len(runs)
    return {run.id: run.cost_usd for run in runs}


async def _chat(db: AsyncSession, org: Organization, owner: User) -> Conversation:
    chat = Conversation(organization_id=org.id, user_id=owner.id, title="Weekly report")
    db.add(chat)
    await db.flush()
    return chat


async def test_run_history_shows_everything_until_it_is_asked_not_to(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    chat = await _run(db, agent, owner)
    watch = await _run(db, agent, owner, surface=RunSurface.PROACTIVE, **_routine("watch"))
    looks = [await _run(db, agent, owner, **marks) for marks in (LOOK, FOLLOW_UPS)]

    everything = await _listed(db, org, RunFilters())
    quiet = await _listed(db, org, RunFilters(include_background=False))

    assert set(everything) == {run.id for run in (chat, watch, *looks)}
    assert set(quiet) == {chat.id, watch.id}


async def test_a_list_and_what_it_leaves_out_add_up_however_it_is_narrowed(
    db: AsyncSession,
) -> None:
    owner, colleague = await make_user(db), await make_user(db)
    org = await make_org(db, owner=owner)
    agent, other = [await _agent(db, org, owner) for _ in range(2)]
    chat = await _chat(db, org, owner)
    version = AgentVersion(
        id=uuid.uuid4(), organization_id=org.id, agent_id=agent.id, version=1, spec={"name": "A"}
    )
    db.add(version)
    await db.flush()
    for cents, (_name, marks, _whose) in enumerate(_kinds(), start=1):
        await _run(
            db,
            agent,
            owner,
            f"0.{cents:02}",
            conversation_id=chat.id,
            agent_version_id=version.id,
            **marks,
        )
        failed = {"at": START + DAY, "status": RunStatus.FAILED, "is_test": True}
        await _run(db, other, colleague, f"1.{cents:02}", **{**failed, **marks})
    watch = await _run(db, agent, owner, "3.00", surface=RunSurface.PROACTIVE, **_routine("watch"))
    await _run(db, agent, owner, "0.50", surface=RunSurface.PROACTIVE, parent_run_id=watch.id)

    narrowed: dict[str, tuple[RunFilters, dict[str, object]]] = {
        "nothing": (RunFilters(), {}),
        "an agent": (RunFilters(), {"agent_id": agent.id}),
        "an agent's delegated runs too": (
            RunFilters(),
            {"agent_id": agent.id, "include_delegations": True},
        ),
        "what one run delegated": (RunFilters(), {"parent_run_id": watch.id}),
        "a person": (RunFilters(user_id=colleague.id), {}),
        "a conversation": (RunFilters(conversation_id=chat.id), {}),
        "a version": (RunFilters(agent_version_id=version.id), {}),
        "a status": (RunFilters(statuses=[RunStatus.FAILED.value]), {}),
        "a window": (RunFilters(started_from=START + DAY, started_to=END), {}),
        "real runs": (RunFilters(is_test=False), {}),
        "no evals": (RunFilters(exclude_surface=RunSurface.EVAL.value), {}),
        "personal looks": (RunFilters(surface=RunSurface.PROACTIVE.value), {}),
        "chats": (RunFilters(surface=RunSurface.WEB.value), {}),
    }
    platform = sum(whose == PLATFORM for _name, _marks, whose in _kinds())
    left_out_of = {}
    for name, (filters, asked) in narrowed.items():
        quiet = replace(filters, include_background=False)
        everything = await _listed(db, org, filters, **asked)
        kept = await _listed(db, org, quiet, **asked)
        left_out = await agent_run_repo.background_left_out(
            db, organization_id=org.id, filters=quiet, **asked
        )
        missing = everything.keys() - kept.keys()
        assert left_out == RunsLeftOut(
            run_count=len(missing),
            cost_usd=sum((everything[run] for run in missing), Decimal(0)),
            partial_run_count=0,
        ), name
        left_out_of[name] = left_out.run_count

    looks = sum(
        whose == PLATFORM and marks["surface"] is RunSurface.PROACTIVE
        for _name, marks, whose in _kinds()
    )
    assert left_out_of == {
        "nothing": 2 * platform,
        "an agent": platform,
        "an agent's delegated runs too": platform,
        "what one run delegated": 0,
        "a person": platform,
        "a conversation": platform,
        "a version": platform,
        "a status": platform,
        "a window": platform,
        "real runs": platform,
        "no evals": 2 * platform,
        "personal looks": 2 * looks,
        "chats": 0,
    }


async def test_what_a_list_leaves_out_is_never_another_persons_or_organizations(
    db: AsyncSession,
) -> None:
    owner, colleague = await make_user(db), await make_user(db)
    org, elsewhere = await make_org(db, owner=owner), await make_org(db, owner=owner)
    agent, foreign = await _agent(db, org, owner), await _agent(db, elsewhere, owner)
    look = await _run(db, agent, owner, "0.10", **LOOK)
    await _run(db, agent, colleague, "0.20", **FOLLOW_UPS)
    await _run(db, foreign, owner, "0.40", **LOOK)
    runner, ctx = AgentRunnerService(db), ctx_for(owner, org)
    quiet = RunFilters(include_background=False)

    everybody = await runner.background_left_out(ctx, filters=quiet)
    mine = await runner.background_left_out(ctx, filters=replace(quiet, user_id=owner.id))
    foreigners = await runner.background_left_out(ctx, agent_id=foreign.id, filters=quiet)
    delegated = await runner.background_left_out(ctx, parent_run_id=look.id, filters=quiet)

    nothing = RunsLeftOut(0, Decimal(0), partial_run_count=0)
    assert everybody == RunsLeftOut(2, Decimal("0.30"), partial_run_count=0)
    assert mine == RunsLeftOut(1, Decimal("0.10"), partial_run_count=0)
    assert (foreigners, delegated) == (nothing, nothing)


async def test_the_cost_left_out_says_when_it_is_only_a_floor(db: AsyncSession) -> None:
    """A model with no price costs nothing on paper, and the bare sum would call it free."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    await _run(db, agent, owner, cost_is_partial=True, **LOOK)
    await _run(db, agent, owner, "0.10", **FOLLOW_UPS)
    await _run(db, agent, owner, cost_is_partial=True)

    left_out = await agent_run_repo.background_left_out(
        db, organization_id=org.id, filters=RunFilters(include_background=False)
    )

    assert left_out == RunsLeftOut(2, Decimal("0.10"), partial_run_count=1)


async def test_conversations_hold_everything_but_evals_and_platform_work(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    sort_of = {(await _run(db, agent, owner, **marks)).id: name for name, marks, _whose in _kinds()}
    await _run(db, agent, owner, status=RunStatus.AWAITING_APPROVAL, surface=RunSurface.PROACTIVE)
    conversations = RunFilters(source=RunSource.CONVERSATION)
    quiet = replace(conversations, include_background=False)

    listed = await _listed(db, org, conversations)
    left_out = await agent_run_repo.background_left_out(db, organization_id=org.id, filters=quiet)

    assert {sort_of[run] for run in listed} == {
        name for name, _marks, whose in _kinds() if whose not in {PLATFORM, MEASURED}
    }
    assert await _listed(db, org, quiet) == listed
    assert left_out == RunsLeftOut(0, Decimal(0), partial_run_count=0)


@pytest.mark.parametrize("one_agent", [False, True], ids=["every agent", "one agent"])
async def test_the_runs_a_person_started_are_the_ones_the_dashboard_counts_as_theirs(
    db: AsyncSession, one_agent: bool
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    somebody_else = await make_user(db)
    sort_of = {(await _run(db, agent, owner, **marks)).id: name for name, marks, _whose in _kinds()}
    await _run(db, agent, owner, parent_run_id=next(iter(sort_of)))
    await _run(db, agent, somebody_else)
    where = RunFilter(user_id=owner.id, agent_id=agent.id if one_agent else None)
    window = {"organization_id": org.id, "start": START, "end": END}
    # Activity lists what was delegated to an agent it is narrowed to.
    narrowed = {"agent_id": agent.id, "include_delegations": True} if one_agent else {}

    listed = await _listed(
        db, org, RunFilters(source=RunSource.PERSON, user_id=owner.id), **narrowed
    )
    people = await agent_run_repo.usage_by_user(db, **window, where=where, limit=10)

    assert {sort_of.get(run, "delegated") for run in listed} == {
        name for name, _marks, whose in _kinds() if whose == OWN
    }
    assert [row.runs for row in people.rows] == [len(listed)]
    assert await agent_run_repo.count_runs(db, **window, where=where) == len(listed)
    assert await agent_run_repo.runs_by_agent(db, **window, where=where) == [
        (agent.id, agent.name, len(listed))
    ]


async def test_platform_work_is_listed_alone_with_the_run_that_waits_for_a_person(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    sort_of = {(await _run(db, agent, owner, **marks)).id: name for name, marks, _whose in _kinds()}
    waiting = await _run(
        db, agent, owner, status=RunStatus.AWAITING_APPROVAL, surface=RunSurface.PROACTIVE
    )

    listed = await _listed(db, org, RunFilters(source=RunSource.PLATFORM_WORK))
    kept = await _listed(db, org, RunFilters(include_background=False))

    assert {sort_of.get(run, "waiting") for run in listed} == {
        "waiting",
        *(name for name, _marks, whose in _kinds() if whose == PLATFORM),
    }
    assert listed.keys() & kept.keys() == {waiting.id}
    assert listed.keys() | kept.keys() == {waiting.id, *sort_of}


async def test_the_next_run_of_a_conversation_is_the_next_answer(db: AsyncSession) -> None:
    """Follow-ups carry the conversation of the answer they come after."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    chat = await _chat(db, org, owner)
    waiting = {"surface": RunSurface.PROACTIVE, "status": RunStatus.AWAITING_APPROVAL}
    first, suggested, again, second, asking, last = [
        await _run(
            db, agent, owner, at=START + timedelta(hours=hour), conversation_id=chat.id, **marks
        )
        for hour, marks in enumerate(({}, FOLLOW_UPS, FOLLOW_UPS, {}, waiting, FOLLOW_UPS))
    ]
    beside = {
        run.id: await agent_run_repo.neighbor_run_ids(db, run)
        for run in (first, suggested, again, second, asking, last)
    }

    assert beside == {
        first.id: (None, second.id),
        suggested.id: (first.id, second.id),
        again.id: (first.id, second.id),
        second.id: (first.id, asking.id),
        asking.id: (second.id, None),
        last.id: (asking.id, None),
    }


def _ago(minutes: int) -> datetime:
    return datetime.now(UTC) - timedelta(minutes=minutes)


async def _published(db: AsyncSession, org: Organization, owner: User) -> Agent:
    agent = await _agent(db, org, owner)
    version = AgentVersion(
        id=uuid.uuid4(), organization_id=org.id, agent_id=agent.id, version=1, spec={"name": "A"}
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    return agent


async def test_an_agent_is_busy_or_was_active_only_for_work_of_its_own(db: AsyncSession) -> None:
    """One agent per sort of run, each with that run under way."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    sort_of: dict[uuid.UUID, str] = {}
    for name, marks, _whose in _kinds():
        agent = await _agent(db, org, owner)
        sort_of[agent.id] = name
        await _run(db, agent, owner, at=_ago(5), status=RunStatus.RUNNING, **marks)
    person = {"organization_id": org.id, "user_id": owner.id}

    shown = await AgentPresenceService(db).for_person(ctx_for(owner, org))
    recent = await agent_presence_repo.recent_agent_ids(db, **person, since=_ago(10), limit=100)
    active = await agent_presence_repo.last_active(db, **person, agent_ids=list(sort_of))

    # A stand-in's run and a measurement are nobody's errand, whoever they name.
    errands = {
        name
        for name, marks, whose in _kinds()
        if whose not in {PLATFORM, MEASURED} and "initiated_by_publisher_fallback" not in marks
    }
    assert {sort_of[item.agent_id] for item in shown.items if item.state != "idle"} == errands
    assert {sort_of[agent_id] for agent_id in recent} == errands
    assert {sort_of[agent_id] for agent_id in active} == errands


@pytest.mark.parametrize("opened", [False, True], ids=["unopened", "opened"])
@pytest.mark.parametrize(
    "status", [RunStatus.RUNNING, RunStatus.FAILED, RunStatus.COMPLETED], ids=str
)
async def test_an_answer_speaks_for_its_agent_whatever_becomes_of_the_follow_ups(
    db: AsyncSession, status: RunStatus, opened: bool
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    chat = await _chat(db, org, owner)
    answer = await _run(db, agent, owner, at=_ago(5), conversation_id=chat.id)
    db.add(
        Message(
            conversation_id=chat.id,
            run_id=answer.id,
            role="assistant",
            content="Spend is 6% over plan.\n\nMostly travel.",
            created_at=_ago(5),
        )
    )
    if opened:
        db.add(ConversationLastRead(conversation_id=chat.id, user_id=owner.id, read_at=_ago(4)))
    await db.flush()
    presence = AgentPresenceService(db)
    before = await presence.for_person(ctx_for(owner, org))

    await _run(
        db,
        agent,
        owner,
        at=_ago(3),
        status=status,
        conversation_id=chat.id,
        error="The provider did not answer.",
        **FOLLOW_UPS,
    )

    after = await presence.for_person(ctx_for(owner, org))
    assert after == before
    (item,) = after.items
    assert [(run.run_id, run.state, run.headline) for run in item.runs] == (
        [] if opened else [(answer.id, "done", "Spend is 6% over plan.")]
    )


@pytest.mark.parametrize("status", WAITING, ids=str)
async def test_platform_work_waiting_for_a_person_is_never_left_out(
    db: AsyncSession, status: RunStatus
) -> None:
    """A watch older than the marker watches carry reads as the platform's own, and can ask."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    waiting = await _run(
        db, agent, owner, "0.40", at=_ago(5), status=status, surface=RunSurface.PROACTIVE
    )
    await _run(db, agent, owner, "0.10", at=_ago(4), **LOOK)
    ctx = ctx_for(owner, org)
    quiet = RunFilters(include_background=False, started_from=_ago(60), started_to=_ago(0))

    listed = await _listed(db, org, quiet)
    left_out = await agent_run_repo.background_left_out(db, organization_id=org.id, filters=quiet)
    exported = await RunExportService(db).export_runs(
        ctx, agent_id=None, parent_run_id=None, include_delegations=False, filters=quiet
    )
    shown = await AgentPresenceService(db).for_person(ctx)

    assert list(listed) == [waiting.id]
    assert left_out == RunsLeftOut(1, Decimal("0.10"), partial_run_count=0)
    assert exported.row_count == 1 and str(waiting.id) in exported.content
    assert [(item.agent_id, item.state) for item in shown.items] == [(agent.id, "waiting")]


async def test_a_failure_counts_against_an_agent_only_for_work_of_its_own(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    sort_of: dict[uuid.UUID, str] = {}
    for name, marks, _whose in _kinds():
        agent = await _published(db, org, owner)
        sort_of[agent.id] = name
        await _run(
            db,
            agent,
            owner,
            status=RunStatus.FAILED,
            agent_version_id=agent.current_version_id,
            **marks,
        )

    counted = await agent_run_repo.failed_by_agent(db, organization_id=org.id, start=START, end=END)

    assert {sort_of[agent_id]: failures for agent_id, failures in counted.items()} == {
        name: 1 for name, _marks, whose in _kinds() if whose not in {PLATFORM, MEASURED}
    }


async def test_an_estimate_is_made_from_what_an_agent_did_for_people(db: AsyncSession) -> None:
    """The platform's calls are newer and far cheaper, and there are enough to fill the sample."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent, unused = await _agent(db, org, owner), await _agent(db, org, owner)
    for cost, tokens in (("0.10", 1000), ("0.30", 3000)):
        await _run(db, agent, owner, cost, input_tokens=tokens, output_tokens=tokens // 10)
    for marks in (LOOK, MEMORY, FOLLOW_UPS, CHANNEL_CHECK, EMPTY_CHECK):
        for worked_for in (agent, unused):
            await _run(
                db,
                worked_for,
                owner,
                "0.001",
                at=START + DAY,
                input_tokens=9,
                output_tokens=1,
                **marks,
            )

    async def estimates(
        of: Agent,
    ) -> tuple[Decimal | None, Decimal | None, tuple[int, float, float]]:
        asked = {"organization_id": org.id, "agent_id": of.id}
        return (
            await agent_run_repo.average_cost(db, **asked, sample=2),
            await fill_repo.agent_average_cost(db, **asked),
            await agent_run_repo.recent_usage(db, **asked, sample=2),
        )

    assert await estimates(agent) == (Decimal("0.20"), Decimal("0.20"), (2, 2000.0, 200.0))
    assert await estimates(unused) == (None, None, (0, 0.0, 0.0))
