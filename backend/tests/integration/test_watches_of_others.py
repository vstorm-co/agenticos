"""Everybody else's watches, over HTTP and against Postgres.

A watch reads one person's own account, so what a colleague may learn of it is decided
row by row: that it exists comes with the organization's run history, the owner's words
with the agent's configuration, and what it found or reads through with nothing at all.
"""

import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, event
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName, Perm, Scope
from app.db.models.agent import Agent
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import ResourceGrant
from app.db.models.user import User
from app.db.models.watch import Watch, WatchAttemptStatus
from app.db.models.workflow import Workflow
from app.main import app
from app.services.authz.types import Credential, Execution, Principal
from tests.integration.virtual_table_support import ctx_for, make_org, make_user

pytestmark = [pytest.mark.anyio, pytest.mark.security]

SHOWN = {
    "id",
    "owner_user_id",
    "owner_name",
    "agent_id",
    "agent_name",
    "title",
    "instructions",
    "interval_minutes",
    "is_active",
    "last_run_at",
    "created_at",
}
CREATED = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
CHECKED = CREATED + timedelta(days=2)


@dataclass(frozen=True)
class Office:
    """Ana watches her own mailbox; Bo works in the same organization."""

    org: Organization
    ana: User
    bo: User
    monitor: Agent


async def _joined(db: AsyncSession, org: Organization, role: OrgRoleName) -> User:
    person = await make_user(db)
    db.add(OrganizationMember(organization_id=org.id, user_id=person.id, role=role.value))
    await db.flush()
    return person


async def _agent(db: AsyncSession, org: Organization, owner: User) -> Agent:
    agent = Agent(
        organization_id=org.id, owner_user_id=owner.id, name="Monitor", slug=f"m-{uuid.uuid4()}"
    )
    db.add(agent)
    await db.flush()
    return agent


async def _watch(
    db: AsyncSession, org: Organization, owner: User, agent: Agent | None, **fields: object
) -> Watch:
    connection = McpConnection(
        user_id=owner.id,
        scope="user",
        purpose="mcp",
        name=f"Private mailbox {uuid.uuid4()}",
        catalog_key="gmail",
        url="https://mail.example/mcp",
    )
    db.add(connection)
    await db.flush()
    watch = Watch(
        **{
            "organization_id": org.id,
            "user_id": owner.id,
            "agent_id": None if agent is None else agent.id,
            "connection_id": connection.id,
            "approved_sources": {"catalog_key": "gmail"},
            "title": "Overdue invoices",
            "instructions": "Mail about a payment that is late",
            "exclusions": ["Newsletters"],
            "notification_channels": ["slack"],
            "interval_minutes": 60,
            "next_run_at": CHECKED,
            "last_run_at": CHECKED,
            "last_attempt_at": CHECKED,
            "last_attempt_status": WatchAttemptStatus.ACCESS_REVOKED,
            "created_at": CREATED,
        }
        | fields
    )
    db.add(watch)
    await db.flush()
    return watch


@pytest.fixture
async def office(db: AsyncSession) -> Office:
    org = await make_org(db, owner=await make_user(db))
    ana = await _joined(db, org, OrgRoleName.MEMBER)
    bo = await _joined(db, org, OrgRoleName.MEMBER)
    return Office(org, ana, bo, await _agent(db, org, ana))


@pytest.fixture
async def ask(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Callable[..., Any]]:
    """`GET /watches` as whoever the test names."""
    monkeypatch.setitem(app.dependency_overrides, deps.get_db_session, lambda: db)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

        async def get(ctx: Principal, **asked: int) -> Response:
            monkeypatch.setitem(app.dependency_overrides, deps.get_auth_context, lambda: ctx)
            return await client.get(f"{settings.API_V1_STR}/watches", params=asked)

        yield get


async def _listed(ask: Callable[..., Any], ctx: Principal, **asked: int) -> dict[str, Any]:
    answer = await ask(ctx, **asked)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def test_a_reader_of_the_run_history_sees_whose_each_watch_is_and_nothing_it_found(
    db: AsyncSession, office: Office, ask: Callable[..., Any]
) -> None:
    office.ana.full_name = "Ana Example"
    watch = await _watch(db, office.org, office.ana, office.monitor, is_active=False)

    listed = await _listed(ask, ctx_for(office.bo, office.org, "builder"))

    assert listed["total"] == 1
    (row,) = listed["items"]
    assert set(row) == SHOWN
    assert row == {
        "id": str(watch.id),
        "owner_user_id": str(office.ana.id),
        "owner_name": "Ana Example",
        "agent_id": str(office.monitor.id),
        "agent_name": "Monitor",
        "title": "Overdue invoices",
        "instructions": "Mail about a payment that is late",
        "interval_minutes": 60,
        "is_active": False,
        "last_run_at": row["last_run_at"],
        "created_at": row["created_at"],
    }
    assert datetime.fromisoformat(row["last_run_at"]) == CHECKED


async def test_the_owners_words_need_the_agents_configuration(
    db: AsyncSession, office: Office, ask: Callable[..., Any]
) -> None:
    """An operator reads every run, and the configuration of their own agents or a shared one."""
    shared = await _agent(db, office.org, office.ana)
    db.add(
        ResourceGrant(
            organization_id=office.org.id,
            resource_type="agent",
            resource_id=shared.id,
            subject_user_id=office.bo.id,
            level="edit",
        )
    )
    hidden = await _watch(db, office.org, office.ana, office.monitor)
    open_ = await _watch(db, office.org, office.ana, shared)

    listed = await _listed(ask, ctx_for(office.bo, office.org, "operator"))

    words = {row["id"]: (row["title"], row["instructions"]) for row in listed["items"]}
    assert words == {
        str(hidden.id): (None, None),
        str(open_.id): ("Overdue invoices", "Mail about a payment that is late"),
    }
    assert {row["agent_name"] for row in listed["items"]} == {"Monitor"}
    assert {row["owner_name"] for row in listed["items"]} == {office.ana.email}


async def test_a_watch_without_an_agent_or_with_a_workflows_own_has_no_words(
    db: AsyncSession, office: Office, ask: Callable[..., Any]
) -> None:
    workflow = Workflow(
        id=uuid.uuid4(),
        organization_id=office.org.id,
        owner_user_id=office.ana.id,
        name="Triage",
        slug=f"triage-{uuid.uuid4().hex[:8]}",
        visibility="private",
        draft_graph={},
    )
    db.add(workflow)
    await db.flush()
    step = await _agent(db, office.org, office.ana)
    step.workflow_id, step.workflow_node_id = workflow.id, uuid.uuid4()
    orphan = await _watch(db, office.org, office.ana, None)
    inside = await _watch(db, office.org, office.ana, step)

    listed = await _listed(ask, ctx_for(office.bo, office.org, "owner"))

    assert {
        row["id"]: (row["agent_name"], row["title"], row["instructions"]) for row in listed["items"]
    } == {str(orphan.id): (None, None, None), str(inside.id): ("Monitor", None, None)}


async def test_without_the_run_history_nobody_elses_watch_is_listed(
    db: AsyncSession, office: Office, ask: Callable[..., Any]
) -> None:
    await _watch(db, office.org, office.ana, office.monitor)

    refused = await ask(ctx_for(office.bo, office.org, "member"))
    assert refused.status_code == 403
    narrow = Principal(
        user_id=office.bo.id,
        organization_id=office.org.id,
        active_member_role="custom",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        role_perms=((Perm.RUNS_VIEW, Scope.ALL),),
    )
    assert [row["title"] for row in (await _listed(ask, narrow))["items"]] == [None]


async def test_only_this_organizations_watches_that_are_still_checked_are_listed(
    db: AsyncSession, office: Office, ask: Callable[..., Any]
) -> None:
    """The reader's own come from `/me/watches`; one whose owner left is not read any more."""
    elsewhere = await make_org(db, owner=office.ana)
    await _watch(db, elsewhere, office.ana, await _agent(db, elsewhere, office.ana))
    await _watch(db, office.org, office.bo, office.monitor)
    left, off = [await _joined(db, office.org, OrgRoleName.MEMBER) for _ in range(2)]
    for person in (left, off):
        await _watch(db, office.org, person, office.monitor)
    await db.execute(delete(OrganizationMember).where(OrganizationMember.user_id == left.id))
    off.is_active = False
    await db.flush()
    listed = await _watch(db, office.org, office.ana, office.monitor)

    answer = await _listed(ask, ctx_for(office.bo, office.org, "owner"))

    assert (answer["total"], [row["id"] for row in answer["items"]]) == (1, [str(listed.id)])


async def test_a_page_holds_the_newest_first_and_costs_the_same_whatever_its_length(
    db: AsyncSession, office: Office, ask: Callable[..., Any]
) -> None:
    watches = [
        await _watch(
            db,
            office.org,
            office.ana,
            await _agent(db, office.org, office.ana),
            created_at=CREATED + timedelta(hours=hour),
        )
        for hour in range(5)
    ]
    reader = ctx_for(office.bo, office.org, "operator")
    statements: list[str] = []
    connection = (await db.connection()).sync_connection
    event.listen(connection, "before_cursor_execute", lambda *args: statements.append(str(args[2])))

    first = await _listed(ask, reader, limit=1)
    single = len(statements)
    statements.clear()
    rest = await _listed(ask, reader, skip=1, limit=100)

    newest = [str(watch.id) for watch in reversed(watches)]
    assert [row["id"] for row in first["items"] + rest["items"]] == newest
    assert first["total"] == rest["total"] == 5
    assert len(statements) == single
