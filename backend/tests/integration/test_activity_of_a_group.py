"""Activity narrowed to one group, over HTTP and against Postgres.

A card on a group's dashboard opens Activity, so the two have to count the same runs:
those of the people who are in the group today. Four routes answer the page, and a
figure that forgets the group reads as the group's while it is the organization's.
"""

import csv
import io
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.config import settings
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import PartialReason, RunStatus, RunSurface
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.group import Group, GroupMember
from app.db.models.ingestion_spend import IngestionSpend
from app.db.models.organization import Organization
from app.db.models.purged_run_spend import PurgedRunSpend
from app.db.models.user import User
from app.main import app
from app.schemas.stats import UsageStats
from app.services.stats import StatsService
from tests.integration.test_platform_work import (
    AGENTS,
    DAY,
    EMPTY_CHECK,
    END,
    FIRST,
    LAST,
    LOOK,
    OWN,
    START,
    WATCH,
    _agent,
    _kinds,
    _run,
)
from tests.integration.virtual_table_support import ctx_for, make_org, make_user

pytestmark = pytest.mark.anyio

LAST_INSTANT = END - timedelta(milliseconds=1)
RUNS = {"started_from": START.isoformat(), "started_to": LAST_INSTANT.isoformat()}
SPEND = {"from": START.isoformat(), "to": LAST_INSTANT.isoformat()}


@dataclass(frozen=True)
class Office:
    """Ana is in Sales, Bo in Sales and Support, Cy left Sales, Dee is in neither."""

    org: Organization
    ana: User
    bo: User
    cy: User
    dee: User
    sales: Group
    support: Group
    desk: Agent
    helper: Agent


async def _group(db: AsyncSession, org: Organization, name: str, *people: User) -> Group:
    group = Group(id=uuid.uuid4(), organization_id=org.id, name=name)
    db.add(group)
    await db.flush()
    db.add_all(
        GroupMember(id=uuid.uuid4(), group_id=group.id, user_id=person.id) for person in people
    )
    await db.flush()
    return group


@pytest.fixture
async def office(db: AsyncSession) -> Office:
    """Everybody has one run of every sort, and the organization a bill of its own."""
    ana, bo, cy, dee = [await make_user(db) for _ in range(4)]
    org = await make_org(db, owner=dee)
    desk, helper = [await _agent(db, org, dee) for _ in range(2)]
    sales = await _group(db, org, "Sales", ana, bo, cy)
    support = await _group(db, org, "Support", bo)
    await db.execute(delete(GroupMember).where(GroupMember.user_id == cy.id))
    for cents, person in ((1, ana), (3, bo), (20, cy), (50, dee)):
        for _name, marks, _whose in _kinds():
            await _run(db, desk, person, f"0.{cents:02}", **marks)
        asked = await _run(db, desk, person, "1.00", at=START + DAY, cost_is_partial=True)
        await _run(
            db,
            helper,
            person,
            "0.40",
            at=START + DAY,
            provider="anthropic",
            parent_run_id=asked.id,
            cache_busts=1,
        )
    await _run(db, desk, None, "5.00")
    db.add_all(
        [
            IngestionSpend(
                organization_id=org.id, model="embed", cost_usd=Decimal(7), created_at=START
            ),
            PurgedRunSpend(
                organization_id=org.id, period_start=START.replace(day=1), cost_usd=Decimal(9)
            ),
        ]
    )
    await db.flush()
    return Office(org, ana, bo, cy, dee, sales, support, desk, helper)


@pytest.fixture
async def http(
    db: AsyncSession, office: Office, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    """The API as somebody who sees every run and is in no group."""
    monkeypatch.setitem(app.dependency_overrides, deps.get_db_session, lambda: db)
    monkeypatch.setitem(
        app.dependency_overrides, deps.get_auth_context, lambda: ctx_for(office.dee, office.org)
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def _get(http: AsyncClient, path: str, **asked: object) -> Any:
    answer = await http.get(
        f"{settings.API_V1_STR}{path}", params={name: str(value) for name, value in asked.items()}
    )
    assert answer.status_code == 200, answer.text
    return answer.json() if "json" in answer.headers["content-type"] else _table(answer.text)


def _table(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def _cost(rows: list[dict[str, str]]) -> Decimal:
    return sum((Decimal(row["cost_usd"]) for row in rows), Decimal(0))


async def _dashboard(db: AsyncSession, office: Office, group: Group | None) -> UsageStats:
    return await StatsService(db).usage(
        ctx_for(office.dee, office.org),
        from_date=FIRST,
        to_date=LAST,
        group_id=group.id if group else None,
    )


@pytest.mark.parametrize("which", ["sales", "support", None])
async def test_every_figure_of_a_dashboard_opens_the_runs_it_counted(
    db: AsyncSession, office: Office, http: AsyncClient, which: str | None
) -> None:
    """On the view of a group and, with none, on the organization's."""
    for person in (office.ana, office.bo, office.dee):
        await _run(db, office.desk, person, status=RunStatus.FAILED)
        await _run(db, office.desk, person, partial_reason=PartialReason.UNVERIFIED.value)
    group: Group | None = getattr(office, which) if which else None
    usage = await _dashboard(db, office, group)
    people = await StatsService(db).usage_by_user(
        ctx_for(office.dee, office.org),
        from_date=FIRST,
        to_date=LAST,
        group_id=group.id if group else None,
        limit=10,
    )
    whose = {"group_id": group.id} if group else {}

    async def listed(**narrowed: object) -> int:
        asked = {"source": "conversation", **whose, **RUNS, **narrowed}
        return (await _get(http, "/runs", **asked))["total"]

    assert usage.by_surface and usage.by_status and usage.by_model and usage.by_agent
    assert usage.total_runs and people.by_user
    assert await listed() == usage.total_runs
    assert [await listed(surface=row.surface_name) for row in usage.by_surface] == [
        row.runs for row in usage.by_surface
    ]
    assert [await listed(status=row.status) for row in usage.by_status] == [
        row.runs for row in usage.by_status
    ]
    completed = next(row.runs for row in usage.by_status if row.status == "completed")
    assert await listed(partial=True) == usage.partial_runs > 0
    assert await listed(status="completed", partial=False) == completed - usage.partial_runs
    assert [await listed(model_label=row.model_label) for row in usage.by_model] == [
        row.runs for row in usage.by_model
    ]
    assert [
        await listed(agent_id=row.agent_id, include_delegations=True) for row in usage.by_agent
    ] == [row.runs for row in usage.by_agent]
    assert [await listed(user_id=row.user_id, source="person") for row in people.by_user] == [
        row.runs for row in people.by_user
    ]


@pytest.mark.parametrize("days", [7, 30])
@pytest.mark.parametrize("which", ["sales", "support", None])
async def test_the_two_run_counts_of_a_person_add_up_to_the_list_their_name_opens(
    db: AsyncSession, office: Office, http: AsyncClient, which: str | None, days: int
) -> None:
    """What they started and what ran without them, with platform work in neither."""
    for person in (office.ana, office.bo, office.dee):
        await _run(db, office.desk, person, "0.10", at=END - 20 * DAY)
        for _ in range(2):
            await _run(db, office.desk, person, "0.10", at=END - 20 * DAY, **WATCH)
        await _run(db, office.desk, person, "0.10", at=END - 20 * DAY, **EMPTY_CHECK)
    await _run(db, office.desk, office.cy, "0.10", at=END - 20 * DAY, **WATCH)
    group: Group | None = getattr(office, which) if which else None
    whose = {"group_id": group.id} if group else {}
    window = {"from": LAST - (days - 1) * DAY, "to": LAST}

    usage = await _get(http, "/stats/usage", group_by="user", **whose, **window)

    kinds = [whose_work for _name, _marks, whose_work in _kinds()]
    earlier = (1, 2) if days == 30 else (0, 0)
    people = {"sales": [office.ana, office.bo], "support": [office.bo]}
    named = people.get(which or "", [office.ana, office.bo, office.cy, office.dee])
    assert {row["user_id"] for row in usage["by_user"]} == {str(person.id) for person in named}
    for row in usage["by_user"]:
        opened = await _get(
            http,
            "/runs",
            user_id=row["user_id"],
            source="conversation",
            **whose,
            started_from=(END - days * DAY).isoformat(),
            started_to=LAST_INSTANT.isoformat(),
        )
        assert opened["total"] == row["runs"] + row["automatic_runs"]
        if group is None:
            theirs = await _get(http, "/stats/usage", user_id=row["user_id"], **window)
            assert (theirs["total_runs"], theirs["automatic_runs"]) == (
                row["runs"],
                row["automatic_runs"],
            )
        if row["user_id"] != str(office.cy.id):
            assert (row["runs"], row["automatic_runs"]) == (
                kinds.count(OWN) + 1 + earlier[0],
                kinds.count(AGENTS) + earlier[1],
            )


@pytest.mark.parametrize("days", [7, 30])
@pytest.mark.parametrize("which", ["sales", "support", None])
async def test_the_spend_card_pays_each_provider_what_activity_says(
    db: AsyncSession, office: Office, http: AsyncClient, which: str | None, days: int
) -> None:
    """Evals and platform work included, and a delegate under its own provider."""
    for person, age in ((office.ana, 20), (office.bo, 2), (office.dee, 2)):
        at = END - age * DAY
        await _run(
            db, office.desk, person, "0.11", at=at, provider="mistral", surface=RunSurface.EVAL
        )
        await _run(db, office.desk, person, "0.07", at=at, provider="google", **LOOK)
        asked = await _run(db, office.desk, person, "0.90", at=at)
        research = {"at": at, "provider": "anthropic", "parent_run_id": asked.id}
        found = await _run(db, office.helper, person, "0.50", **research)
        await _run(db, office.desk, person, "0.20", at=at, parent_run_id=found.id, provider="groq")
    group: Group | None = getattr(office, which) if which else None
    whose = {"group_id": group.id} if group else {}
    window = {"from": LAST - (days - 1) * DAY, "to": LAST}

    usage = await _get(http, "/stats/usage", **whose, **window)
    spend = await _get(
        http,
        "/spend",
        **whose,
        **{"from": (END - days * DAY).isoformat(), "to": LAST_INSTANT.isoformat()},
    )

    card = {row["provider"]: Decimal(row["cost_usd"]) for row in usage["cost"]["by_provider"]}
    assert card == {row["provider"]: Decimal(row["cost_usd"]) for row in spend["by_provider"]}
    assert {"openai", "anthropic", "mistral", "google", "groq"} == card.keys()
    cost = usage["cost"]
    assert sum(card.values()) == Decimal(cost["period_usd"]) - Decimal(cost["ingestion_usd"])


async def test_a_card_about_one_agent_or_person_pays_providers_for_the_cost_it_shows(
    db: AsyncSession, office: Office
) -> None:
    """What the agent did for another agent is in the other one's bill."""
    asked = await _run(db, office.helper, office.ana, "0.90")
    done = await _run(db, office.desk, office.ana, "0.50", provider="groq", parent_run_id=asked.id)
    await _run(db, office.helper, office.ana, "0.20", provider="mistral", parent_run_id=done.id)

    async def shown(**narrowed: uuid.UUID) -> tuple[dict[str | None, Decimal], Decimal]:
        usage = await StatsService(db).usage(
            ctx_for(office.dee, office.org), from_date=FIRST, to_date=LAST, **narrowed
        )
        assert usage.cost is not None
        return {row.provider: row.cost_usd for row in usage.cost.by_provider}, usage.cost.period_usd

    helper, helpers_cost = await shown(agent_id=office.helper.id)
    desk, desks_cost = await shown(agent_id=office.desk.id)
    ana, anas_cost = await shown(user_id=office.ana.id)

    assert helper == {
        "openai": Decimal("0.40"),
        "groq": Decimal("0.30"),
        "mistral": Decimal("0.20"),
    }
    assert sum(helper.values()) == helpers_cost
    assert desk.keys() == {"openai", "anthropic"}
    assert sum(desk.values()) == desks_cost
    assert ana.keys() == {"openai", "anthropic", "groq", "mistral"}
    assert sum(ana.values()) == anas_cost


@pytest.mark.parametrize("which", ["sales", "support", None])
async def test_an_agents_row_in_spend_opens_the_runs_it_counted(
    db: AsyncSession, office: Office, http: AsyncClient, which: str | None
) -> None:
    """Without what it did for another agent, which is in that agent's row."""
    suggester = await _agent(db, office.org, office.dee)
    for person in (office.ana, office.bo, office.dee):
        await _run(db, suggester, person, "0.02", **LOOK)
        asked = await _run(db, office.helper, person, "0.60")
        await _run(db, office.desk, person, "0.30", parent_run_id=asked.id)
    group: Group | None = getattr(office, which) if which else None
    whose = {"group_id": group.id} if group else {}

    spend = await _get(http, "/spend", **whose, **SPEND)

    rows = {row["agent_id"]: row for row in spend["by_agent"]}
    assert rows.keys() == {str(agent.id) for agent in (office.desk, office.helper, suggester)}
    alone = rows.pop(str(suggester.id))
    for agent_id, row in rows.items():
        opened = await _get(
            http, "/runs", agent_id=agent_id, include_background=False, **whose, **RUNS
        )
        left_out = opened["background_left_out"]
        assert opened["total"] == row["run_count"] - row["background_run_count"] > 0
        assert left_out["run_count"] == row["background_run_count"]
        assert Decimal(left_out["cost_usd"]) == Decimal(row["background_usd"])
    platform = await _get(
        http, "/runs", agent_id=alone["agent_id"], source="platform_work", **whose, **RUNS
    )
    assert platform["total"] == alone["run_count"] == alone["background_run_count"] > 0


@pytest.mark.parametrize(("which", "whose"), [("sales", ["ana", "bo"]), ("support", ["bo"])])
async def test_a_groups_spend_is_what_its_dashboard_says_it_cost(
    db: AsyncSession, office: Office, http: AsyncClient, which: str, whose: list[str]
) -> None:
    group: Group = getattr(office, which)
    usage = await _dashboard(db, office, group)

    spend = await _get(http, "/spend", group_id=group.id, **SPEND)

    assert usage.cost is not None
    cost = usage.cost.period_usd
    each = {"ana": Decimal("0.01"), "bo": Decimal("0.03")}
    assert cost == sum(1 + len(_kinds()) * each[person] for person in whose)
    assert Decimal(spend["window_cost_usd"]) == cost
    splits = ("by_agent", "by_provider", "by_key", "by_day")
    assert {split: _cost(spend[split]) for split in splits} == dict.fromkeys(splits, cost)
    assert Decimal(spend["by_agent"][0]["background_usd"]) == usage.cost.background_usd
    assert spend["partial_run_count"] == len(whose)
    assert [(row["agent_id"], row["run_count"]) for row in spend["cache_by_agent_model"]] == [
        (str(office.helper.id), len(whose))
    ]


async def test_a_groups_spend_has_no_figure_of_the_whole_organization(
    office: Office, http: AsyncClient, db: AsyncSession
) -> None:
    """The month, a cap and a deleted run's cost hold people the group does not."""
    later = await _agent(db, office.org, office.dee)
    await _run(db, later, office.ana, "2.00", at=datetime.now(UTC))
    capped = AgentVersion(
        id=uuid.uuid4(),
        organization_id=office.org.id,
        agent_id=office.desk.id,
        version=1,
        spec={"budget": {"monthly_usd": 50}},
    )
    db.add(capped)
    await db.flush()
    office.desk.current_version_id = capped.id
    await db.flush()

    everybody = await _get(http, "/spend", **SPEND)
    group = await _get(http, "/spend", group_id=office.sales.id, **SPEND)

    assert Decimal(everybody["month_to_date_usd"]) >= 2
    assert Decimal(everybody["window_retained_usd"]) == 9
    at_work = [str(office.desk.id), str(office.helper.id)]
    caps = {row["agent_id"]: row["monthly_cap_usd"] for row in everybody["by_agent"]}
    assert caps.keys() == {*at_work, str(later.id)}
    assert Decimal(caps[at_work[0]]) == 50
    assert group["month_to_date_usd"] is None
    assert Decimal(group["window_retained_usd"]) == 0
    assert [
        (row["agent_id"], row["month_to_date_usd"], row["monthly_cap_usd"])
        for row in group["by_agent"]
    ] == [(agent, None, None) for agent in at_work]


async def test_what_a_groups_list_leaves_out_is_its_own_platform_work(
    db: AsyncSession, office: Office, http: AsyncClient
) -> None:
    usage = await _dashboard(db, office, office.sales)
    asked = {"group_id": office.sales.id, **RUNS}

    everything = await _get(http, "/runs", **asked)
    quiet = await _get(http, "/runs", include_background=False, **asked)

    left_out = quiet["background_left_out"]
    assert left_out["run_count"] == everything["total"] - quiet["total"] > 0
    assert usage.cost is not None
    assert Decimal(left_out["cost_usd"]) == usage.cost.background_usd


async def test_a_groups_files_hold_what_its_pages_show(
    db: AsyncSession, office: Office, http: AsyncClient
) -> None:
    usage = await _dashboard(db, office, office.sales)
    listed = await _get(http, "/runs", group_id=office.sales.id, **RUNS)

    runs = await _get(http, "/runs/export", group_id=office.sales.id, **RUNS)
    spend = await _get(http, "/spend/export", group_id=office.sales.id, **SPEND)

    assert len(runs) == listed["total"]
    assert {row["user_id"] for row in runs} == {str(office.ana.id), str(office.bo.id)}
    assert usage.cost is not None
    assert _cost(runs) == _cost(spend) == usage.cost.period_usd
    assert [row["agent_id"] for row in spend] == [str(office.desk.id), str(office.helper.id)]
    audited = await db.scalars(
        select(AppAdminAuditLog).where(AppAdminAuditLog.action.like("%.export"))
    )
    assert {entry.action: entry.details["filters"] for entry in audited} == {
        "runs.export": ["group_id"],
        "spend.export": ["group_id"],
    }


async def test_a_run_counts_in_the_groups_its_person_is_in_today(
    db: AsyncSession, office: Office, http: AsyncClient
) -> None:
    each = 1 + len(_kinds())

    async def runs_of(person: User, group: Group) -> int:
        asked = {"group_id": group.id, "user_id": person.id, **RUNS}
        return (await _get(http, "/runs", **asked))["total"]

    assert [await runs_of(office.bo, group) for group in (office.sales, office.support)] == [
        each,
        each,
    ]
    assert await runs_of(office.cy, office.sales) == 0
    db.add(GroupMember(id=uuid.uuid4(), group_id=office.sales.id, user_id=office.cy.id))
    await db.flush()
    assert await runs_of(office.cy, office.sales) == each


@pytest.mark.security
@pytest.mark.parametrize(
    ("path", "window"),
    [("/runs", RUNS), ("/runs/export", RUNS), ("/spend", SPEND), ("/spend/export", SPEND)],
)
async def test_another_organizations_group_is_not_found(
    db: AsyncSession, office: Office, http: AsyncClient, path: str, window: dict[str, str]
) -> None:
    """Even one a colleague is in, whose name on runs here would tell who is in it there."""
    elsewhere = await _group(db, await make_org(db, owner=office.dee), "Theirs", office.ana)

    for group_id in (elsewhere.id, uuid.uuid4()):
        answer = await http.get(
            f"{settings.API_V1_STR}{path}", params={"group_id": str(group_id), **window}
        )

        assert answer.status_code == 404, answer.text
        assert answer.json()["error"]["message"] == "Group not found"
