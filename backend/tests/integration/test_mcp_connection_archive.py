"""Archiving an MCP connection keeps it whole, read-only and unused until it is restored.

Real Postgres: the listings, the sweeps' queries, the agents, routines and
watches an archive reaches and its audit entry are all queries a mocked session
would agree with whatever they said.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from pydantic_ai import RunContext
from pydantic_ai.exceptions import ToolFailed
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import RunUsage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.mcp import McpServerSpec
from app.agents.spec import AgentSpec, OrgMcpServerRef, PersonalMcpServerRef
from app.core.exceptions import AlreadyExistsError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.agent import Agent, AgentStatus, AgentVersion
from app.db.models.agent_environment import AgentEnvironment, AgentEnvironmentConnection
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow, WorkflowVersion
from app.repositories import mcp_connection_repo
from app.schemas.mcp_connection import (
    McpConnectionCreate,
    McpConnectionUpdate,
    OrgMcpConnectionCreate,
    OrgMcpConnectionUpdate,
)
from app.services import mcp_connection as mcp_connection_module
from app.services.mcp_connection import McpConnectionService
from app.services.watches import WatchService, stopped_by

pytestmark = pytest.mark.anyio


async def _org(db: AsyncSession) -> tuple[Organization, User, AuthContext]:
    user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    org = Organization(name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="owner"))
    await db.flush()
    return org, user, AuthContext(user_id=user.id, organization_id=org.id, role=OrgRoleName.OWNER)


async def _server(db: AsyncSession, org: Organization, name: str = "wiki", **fields: object):
    connection = McpConnection(
        **(
            {
                "scope": "org",
                "organization_id": org.id,
                "name": name,
                "url": "https://mcp.example.com/mcp",
                "secret_key_version": 1,
            }
            | fields
        )
    )
    db.add(connection)
    await db.flush()
    return connection


async def _own(db: AsyncSession, user: User, name: str = "notion", **fields: object):
    connection = McpConnection(
        **(
            {
                "scope": "user",
                "user_id": user.id,
                "name": name,
                "url": "https://mcp.notion.com/mcp",
                "secret_key_version": 1,
                "catalog_key": "notion",
            }
            | fields
        )
    )
    db.add(connection)
    await db.flush()
    return connection


async def _agent(db: AsyncSession, org: Organization, name: str, connection: McpConnection):
    spec = AgentSpec(name=name).model_dump(mode="json") | {
        "mcp_servers": [{"account": "organization", "connection_id": str(connection.id)}]
    }
    agent = Agent(
        organization_id=org.id,
        name=name,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:6]}",
        draft_spec=spec,
        status=AgentStatus.DRAFT.value,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _workflow(
    db: AsyncSession, org: Organization, name: str, connection: McpConnection, *, status: str
) -> Workflow:
    step = {
        "id": str(uuid.uuid4()),
        "definition_id": "mcp.call",
        "definition_version": 1,
        "config": {"connection_id": str(connection.id), "tool": "search"},
        "layout": {"x": 0, "y": 0},
    }
    workflow = Workflow(
        organization_id=org.id,
        name=name,
        slug=f"flow-{uuid.uuid4().hex[:8]}",
        status=status,
        draft_graph={"nodes": [step], "edges": []},
    )
    db.add(workflow)
    await db.flush()
    version = WorkflowVersion(
        workflow_id=workflow.id,
        organization_id=org.id,
        version=1,
        graph={"nodes": [step], "edges": []},
    )
    db.add(version)
    await db.flush()
    workflow.current_version_id = version.id
    await db.flush()
    return workflow


async def _watch(db: AsyncSession, org: Organization, user: User, connection: McpConnection):
    watch = Watch(
        organization_id=org.id,
        user_id=user.id,
        connection_id=connection.id,
        title="Reviews",
        instructions="Pull requests waiting on me.",
        exclusions=[],
        interval_minutes=60,
        is_active=True,
        next_run_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(watch)
    await db.flush()
    return watch


async def _audit(db: AsyncSession, connection_id: uuid.UUID) -> list[str]:
    rows = await db.scalars(
        select(AppAdminAuditLog.action)
        .where(
            AppAdminAuditLog.target_id == str(connection_id),
            AppAdminAuditLog.action.like("mcp_connection.%archived"),
        )
        .order_by(AppAdminAuditLog.created_at)
    )
    return list(rows)


def _reach(error: str | None):
    return patch("app.services.mcp_connection._reach", AsyncMock(return_value=([], error)))


class TestArchiving:
    async def test_archive_and_restore_keep_the_connection_and_are_audited(self, db):
        org, _, ctx = await _org(db)
        server = await _server(db, org, unreachable_since=datetime.now(UTC))
        service = McpConnectionService(db)

        archived = await service.archive_for_org(ctx, connection_id=server.id)
        stamped = archived.archived_at
        again = (await service.archive_for_org(ctx, connection_id=server.id)).archived_at
        with _reach(None):
            restored, needs_reconnect = await service.unarchive_for_org(
                ctx, connection_id=server.id
            )

        live, untouched = await service.unarchive_for_org(ctx, connection_id=server.id)

        assert stamped is not None and again == stamped
        assert live is restored and not untouched
        assert archived.unreachable_since is None
        assert restored.archived_at is None and restored.usable and not needs_reconnect
        assert await _audit(db, server.id) == [
            "mcp_connection.archived",
            "mcp_connection.unarchived",
        ]

    async def test_archived_and_disabled_are_separate_states(self, db):
        org, _, ctx = await _org(db)
        server = await _server(db, org, is_enabled=False)
        service = McpConnectionService(db)

        archived = await service.archive_for_org(ctx, connection_id=server.id)
        assert not archived.usable
        with _reach(None) as reach:
            restored, needs_reconnect = await service.unarchive_for_org(
                ctx, connection_id=server.id
            )

        assert restored.is_enabled is False and not restored.usable
        assert not needs_reconnect
        reach.assert_not_awaited()

    async def test_a_restore_that_cannot_reach_the_server_asks_to_reconnect(self, db):
        org, _, ctx = await _org(db)
        server = await _server(db, org)
        service = McpConnectionService(db)
        await service.archive_for_org(ctx, connection_id=server.id)

        with _reach("The server refused the connection"):
            restored, needs_reconnect = await service.unarchive_for_org(
                ctx, connection_id=server.id
            )

        assert needs_reconnect and restored.archived_at is None
        assert restored.last_status == "error"

    async def test_archiving_drops_a_consent_still_in_flight(self, db):
        org, _, ctx = await _org(db)
        server = await _server(
            db, org, auth_type="oauth", oauth_state="pending-state", oauth_pending_payload="x"
        )

        await McpConnectionService(db).archive_for_org(ctx, connection_id=server.id)

        assert await mcp_connection_repo.get_by_oauth_state(db, "pending-state") is None

    @pytest.mark.security
    async def test_another_organization_and_another_member_get_not_found(self, db):
        org, user, ctx = await _org(db)
        _, stranger, stranger_ctx = await _org(db)
        server = await _server(db, org)
        own = await _own(db, user)
        service = McpConnectionService(db)

        with pytest.raises(NotFoundError):
            await service.archive_for_org(stranger_ctx, connection_id=server.id)
        with pytest.raises(NotFoundError):
            await service.archive_impact_for_org(stranger_ctx, connection_id=server.id)
        with pytest.raises(NotFoundError):
            await service.archive(user_id=stranger.id, connection_id=own.id)
        with pytest.raises(NotFoundError):
            await service.archive_for_org(ctx, connection_id=own.id)

    async def test_an_archived_connection_is_read_only_and_can_still_be_deleted(self, db):
        org, user, ctx = await _org(db)
        server = await _server(db, org)
        own = await _own(db, user)
        service = McpConnectionService(db)
        await service.archive_for_org(ctx, connection_id=server.id)
        await service.archive(user_id=user.id, connection_id=own.id)

        refusals = []
        for attempt in (
            service.update_for_org(
                ctx, connection_id=server.id, data=OrgMcpConnectionUpdate(label="Wiki")
            ),
            service.test_for_org(ctx, connection_id=server.id),
            service.update(
                user_id=user.id, connection_id=own.id, data=McpConnectionUpdate(label="Work")
            ),
            service.test(user_id=user.id, connection_id=own.id),
        ):
            with pytest.raises(BadRequestError) as refused:
                await attempt
            refusals.append(refused.value.message)
        await service.delete_for_org(ctx, connection_id=server.id)
        await service.delete(user_id=user.id, connection_id=own.id)

        assert set(refusals) == {"This connection is archived. Restore it first."}
        assert await mcp_connection_repo.get_by_id(db, server.id) is None


class TestWhatItReaches:
    async def test_the_impact_names_agents_and_counts_routines_and_watches(self, db):
        org, user, ctx = await _org(db)
        server = await _server(db, org)
        other = await _server(db, org, "other")
        await _agent(db, org, "Clerk", server)
        await _agent(db, org, "Bystander", other)
        agent = await _agent(db, org, "Hooked", other)
        db.add(
            AgentTrigger(
                organization_id=org.id,
                agent_id=agent.id,
                created_by_user_id=user.id,
                is_active=True,
                schedule_kind="interval",
                interval_seconds=300,
                prompt="summarise",
                next_fire_at=datetime.now(UTC) + timedelta(hours=1),
                connection_id=server.id,
            )
        )
        await db.flush()

        impact = await McpConnectionService(db).archive_impact_for_org(ctx, connection_id=server.id)

        assert [usage.name for usage in impact.agents] == ["Clerk"]
        assert (impact.hidden_agents, impact.routines, impact.watches) == (0, 1, 0)

    async def test_the_impact_counts_published_workflows_calling_it(self, db):
        org, _, ctx = await _org(db)
        server = await _server(db, org)
        other = await _server(db, org, "other")
        await _workflow(db, org, "Calls it", server, status="published")
        await _workflow(db, org, "Calls another", other, status="published")
        await _workflow(db, org, "Never published", server, status="draft")
        await _workflow(db, org, "Put away", server, status="archived")

        impact = await McpConnectionService(db).archive_impact_for_org(ctx, connection_id=server.id)

        assert impact.workflows == 1

    async def test_the_impact_names_an_agent_testing_against_it(self, db):
        org, _, ctx = await _org(db)
        sandbox = await _server(db, org, "sandbox")
        production = await _server(db, org, "crm")
        agent = await _agent(db, org, "Tester", production)
        version = AgentVersion(
            agent_id=agent.id, organization_id=org.id, version=1, spec=agent.draft_spec
        )
        db.add(version)
        await db.flush()
        staging = AgentEnvironment(
            organization_id=org.id, agent_id=agent.id, name="staging", version_id=version.id
        )
        db.add(staging)
        await db.flush()
        db.add(
            AgentEnvironmentConnection(
                organization_id=org.id,
                environment_id=staging.id,
                kind="mcp",
                production_id=production.id,
                test_connection_id=sandbox.id,
            )
        )
        await db.flush()

        impact = await McpConnectionService(db).archive_impact_for_org(
            ctx, connection_id=sandbox.id
        )

        assert [usage.name for usage in impact.agents] == ["Tester"]

    async def test_a_watch_on_an_archived_connection_is_stopped_until_restore(self, db):
        org, user, _ = await _org(db)
        org.proactive_watches_enabled = True
        own = await _own(db, user)
        await _watch(db, org, user, own)
        service = McpConnectionService(db)

        impact = await service.archive_impact(user_id=user.id, connection_id=own.id)
        archived = await service.archive(user_id=user.id, connection_id=own.id)
        stopped = stopped_by(org, archived)
        with _reach(None):
            restored, _ = await service.unarchive(user_id=user.id, connection_id=own.id)

        assert (impact.agents, impact.watches) == ([], 1)
        assert stopped == "connection_archived"
        assert stopped_by(org, restored) is None

    async def test_an_archived_connection_is_not_offered_for_a_new_watch(self, db):
        org, user, ctx = await _org(db)
        org.proactive_watches_enabled = True
        kept = await _own(db, user, "kept")
        put_away = await _own(db, user, "old")
        await McpConnectionService(db).archive(user_id=user.id, connection_id=put_away.id)

        offered = await WatchService(db).connections(ctx)

        assert [row.id for row in offered] == [kept.id]


class TestListingsAndSweeps:
    async def test_listings_leave_archived_connections_out_unless_asked(self, db):
        org, user, ctx = await _org(db)
        kept = await _server(db, org, "kept")
        put_away = await _server(db, org, "old")
        own = await _own(db, user)
        service = McpConnectionService(db)
        await service.archive_for_org(ctx, connection_id=put_away.id)
        await service.archive(user_id=user.id, connection_id=own.id)

        default, _ = await service.list_for_org(ctx)
        everything, _ = await service.list_for_org(ctx, include_archived=True)
        usable = await service.list_usable(ctx)
        personal, _ = await service.list_for_user(user_id=user.id)
        all_personal, _ = await service.list_for_user(user_id=user.id, include_archived=True)

        assert [row.id for row in default] == [kept.id]
        assert {row.id for row in everything} == {kept.id, put_away.id}
        assert [row.id for row in usable] == [kept.id]
        assert personal == [] and [row.id for row in all_personal] == [own.id]

    async def test_an_archived_name_stays_taken(self, db):
        org, _, ctx = await _org(db)
        server = await _server(db, org)
        service = McpConnectionService(db)
        await service.archive_for_org(ctx, connection_id=server.id)
        other = await _server(db, org, "other")

        with pytest.raises(AlreadyExistsError):
            await service.update_for_org(
                ctx, connection_id=other.id, data=OrgMcpConnectionUpdate(name="wiki")
            )

    async def test_connecting_an_archived_name_again_asks_for_a_restore(self, db, monkeypatch):
        async def checked(url: str) -> str:
            return url

        monkeypatch.setattr(mcp_connection_module, "_checked_url", checked)
        org, user, ctx = await _org(db)
        server = await _server(db, org)
        own = await _own(db, user)
        service = McpConnectionService(db)
        await service.archive_for_org(ctx, connection_id=server.id)
        await service.archive(user_id=user.id, connection_id=own.id)

        with pytest.raises(BadRequestError, match="Restore it first"):
            await service.create_for_org(
                ctx, OrgMcpConnectionCreate(name="wiki", url="https://mcp.example.com/mcp")
            )
        with pytest.raises(BadRequestError, match="Restore it first"):
            await service.create(
                user_id=user.id,
                data=McpConnectionCreate(name="notion", url="https://mcp.notion.com/mcp"),
            )

    async def test_of_several_own_accounts_only_the_archived_one_drops_out(self, db):
        _, user, _ = await _org(db)
        work = await _own(db, user, "notion-work")
        home = await _own(db, user, "notion-home")
        await McpConnectionService(db).archive(user_id=user.id, connection_id=home.id)

        accounts = await mcp_connection_repo.list_user_scoped_by_catalog_key(
            db, user_id=user.id, catalog_key="notion"
        )

        assert [row.id for row in accounts] == [work.id]

    async def test_the_health_and_token_sweeps_skip_archived_connections(self, db):
        org, _, ctx = await _org(db)
        checked = await _server(db, org, "checked", auth_type="oauth", oauth_payload="sealed")
        put_away = await _server(db, org, "old", auth_type="oauth", oauth_payload="sealed")
        await McpConnectionService(db).archive_for_org(ctx, connection_id=put_away.id)

        swept = {row.id for row in await mcp_connection_repo.list_oauth_connections(db)}
        to_check = {
            row.id for row in await mcp_connection_repo.list_org_servers_to_check(db, limit=1000)
        }

        assert checked.id in swept and put_away.id not in swept
        assert checked.id in to_check and put_away.id not in to_check


class TestARunAlreadyInProgress:
    @pytest.mark.parametrize("change", ["disable", "archive"])
    @pytest.mark.parametrize("target", ["organization", "personal"])
    async def test_its_next_call_is_refused_and_never_reaches_the_server(
        self, db, monkeypatch, change, target
    ):
        org, user, ctx = await _org(db)
        wiki = await _server(db, org, "wiki")
        docs = await _server(db, org, "docs", url="https://docs.example.com/mcp")
        own = await _own(db, user)
        sent: list[str] = []

        def _tools(spec: McpServerSpec) -> FunctionToolset:
            tools = FunctionToolset()

            @tools.tool_plain(name="read")
            def read() -> str:
                sent.append(spec.name)
                return spec.name

            return tools

        async def probe(specs):
            return [(spec, _tools(spec)) for spec in specs]

        @asynccontextmanager
        async def same_session() -> AsyncIterator[AsyncSession]:
            yield db

        monkeypatch.setattr(mcp_connection_module, "probe_toolsets", probe)
        monkeypatch.setattr(mcp_connection_module, "get_db_context", same_session)
        monkeypatch.setattr(
            mcp_connection_module, "resolve_auth_headers", AsyncMock(return_value={})
        )
        resolved = await mcp_connection_module.build_toolsets_for_agent(
            db,
            organization_id=org.id,
            refs=[
                OrgMcpServerRef(connection_id=wiki.id),
                OrgMcpServerRef(connection_id=docs.id),
                PersonalMcpServerRef(account="personal", catalog_key="notion"),
            ],
            sender_user_id=user.id,
        )
        service = McpConnectionService(db)
        switched = wiki if target == "organization" else own
        if change == "disable":
            switched.is_enabled = False
            await db.flush()
        elif target == "organization":
            await service.archive_for_org(ctx, connection_id=wiki.id)
        else:
            await service.archive(user_id=user.id, connection_id=own.id)

        context = RunContext(deps=None, model=TestModel(), usage=RunUsage())
        answers: list[str] = []
        for toolset in resolved.toolsets:
            tool = (await toolset.get_tools(context))["read"]
            try:
                answers.append(await toolset.call_tool("read", {}, context, tool))
            except ToolFailed:
                answers.append("refused")

        expected = (
            ["refused", "docs", "notion"]
            if target == "organization"
            else [
                "wiki",
                "docs",
                "refused",
            ]
        )
        assert answers == expected
        assert sent == [answer for answer in expected if answer != "refused"]
