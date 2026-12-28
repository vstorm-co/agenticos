"""The MCP rule against a real database: organization servers no agent calls.

What a mock cannot show: that "not called" is read from the last-use copy the
daily pass writes from real tool calls; that a server bound to an agent that ran,
or held by a routine, a watch or a published workflow, is never flagged; that a
member's own connection and an account connection are never judged; that outage
alerts are counted per outage rather than per recipient; and that a server's
suggestion reaches only those who may manage it.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import NotFoundError
from app.core.permissions import Perm
from app.db.models.agent import Agent, AgentStatus, AgentVersion
from app.db.models.agent_environment import AgentEnvironment, AgentEnvironmentConnection
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.housekeeping import HousekeepingFinding
from app.db.models.mcp_connection import McpConnection
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.resource_grant import Visibility
from app.db.models.resource_last_use import ResourceLastUse
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow, WorkflowVersion
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.agent_registry import AgentRegistryService
from app.services.authz import PrincipalService
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _server(
    db: AsyncSession,
    tenant: Tenant,
    *,
    created_days: int = 200,
    archived_days: int | None = None,
    **fields: object,
) -> McpConnection:
    server = McpConnection(
        **(
            {
                "scope": "org",
                "organization_id": tenant.org.id,
                "name": f"server-{uuid.uuid4().hex[:8]}",
                "url": "https://mcp.example.com/mcp",
                "secret_key_version": 1,
                "catalog_key": "wiki",
            }
            | fields
        )
    )
    db.add(server)
    await db.flush()
    server.created_at = _days_ago(created_days)
    server.archived_at = None if archived_days is None else _days_ago(archived_days)
    await db.flush()
    return server


async def _called(
    db: AsyncSession, tenant: Tenant, server: McpConnection, *, days_ago: int
) -> None:
    db.add(
        ResourceLastUse(
            organization_id=tenant.org.id,
            resource_type="mcp_connection",
            resource_id=server.id,
            last_used_at=_days_ago(days_ago),
        )
    )
    await db.flush()


def _spec(server: McpConnection) -> dict[str, object]:
    return AgentSpec(name="Support").model_dump(mode="json") | {
        "mcp_servers": [{"account": "organization", "connection_id": str(server.id)}]
    }


async def _binding(db: AsyncSession, agent: Agent, server: McpConnection) -> Agent:
    agent.draft_spec = _spec(server)
    await db.flush()
    return agent


async def _served(db: AsyncSession, tenant: Tenant, agent: Agent, server: McpConnection) -> None:
    """The agent's draft binds nothing; the version its environment serves binds the server."""
    agent.draft_spec = AgentSpec(name="Support").model_dump(mode="json")
    version = AgentVersion(
        agent_id=agent.id, organization_id=tenant.org.id, version=2, spec=_spec(server)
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


async def _ran(db: AsyncSession, tenant: Tenant, agent: Agent, *, days_ago: int) -> None:
    db.add(
        ResourceLastUse(
            organization_id=tenant.org.id,
            resource_type="agent",
            resource_id=agent.id,
            last_used_at=_days_ago(days_ago),
        )
    )
    await db.flush()


async def _workflow(
    db: AsyncSession, tenant: Tenant, server: McpConnection, *, status: str
) -> Workflow:
    step = {
        "id": str(uuid.uuid4()),
        "definition_id": "mcp.call",
        "definition_version": 1,
        "config": {"connection_id": str(server.id), "tool": "search"},
        "layout": {"x": 0, "y": 0},
    }
    workflow = Workflow(
        organization_id=tenant.org.id,
        name="Calls it",
        slug=f"flow-{uuid.uuid4().hex[:8]}",
        status=status,
        draft_graph={"nodes": [step], "edges": []},
    )
    db.add(workflow)
    await db.flush()
    version = WorkflowVersion(
        workflow_id=workflow.id,
        organization_id=tenant.org.id,
        version=1,
        graph={"nodes": [step], "edges": []},
    )
    db.add(version)
    await db.flush()
    workflow.current_version_id = version.id
    await db.flush()
    return workflow


async def _outage(
    db: AsyncSession, tenant: Tenant, server: McpConnection, *, days_ago: int, recipients: int
) -> None:
    since = _days_ago(days_ago)
    for _ in range(recipients):
        person = await tenant.person("admin")
        notification = Notification(
            organization_id=tenant.org.id,
            recipient_user_id=person.user_id,
            event_type=NotificationEventType.MCP_SERVER_DOWN.value,
            occurrence_id=f"{server.id}:{since.isoformat()}",
            summary="The MCP server stopped answering.",
        )
        db.add(notification)
        await db.flush()
        notification.created_at = since
    await db.flush()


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


class TestMcpUnused:
    async def test_sixty_days_without_a_tool_call_is_suggested_for_archiving(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        fresh = await _server(db, tenant, created_days=59)
        due = await _server(db, tenant, created_days=60)
        late = await _server(db, tenant, created_days=61)
        recently = await _server(db, tenant)
        await _called(db, tenant, recently, days_ago=10)
        long_ago = await _server(db, tenant, is_enabled=False)
        await _called(db, tenant, long_ago, days_ago=90)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, fresh.id, "mcp_unused") is None
        assert await _finding(db, recently.id, "mcp_unused") is None
        flagged = await _finding(db, due.id, "mcp_unused")
        assert flagged is not None
        assert flagged.resource_type == "mcp_connection"
        assert flagged.reason_key == "not_called"
        assert flagged.params["last_called_at"] is None
        assert flagged.params["checks_per_day"] == 96
        assert flagged.params["server_key"] == "wiki"
        assert await _finding(db, late.id, "mcp_unused") is not None
        disabled = await _finding(db, long_ago.id, "mcp_unused")
        assert disabled is not None
        assert disabled.params["last_called_at"] == _days_ago(90).isoformat()
        assert disabled.params["checks_per_day"] == 0

    async def test_only_organization_servers_are_judged(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        own = await _server(
            db,
            tenant,
            scope="user",
            organization_id=None,
            user_id=tenant.owner.user_id,
        )
        mailbox = await _server(db, tenant, purpose="account", account_email="desk@example.com")
        archived = await _server(db, tenant, archived_days=10)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        for connection in (own, mailbox, archived):
            assert await _finding(db, connection.id, "mcp_unused") is None

    async def test_a_server_waits_behind_its_agents_and_is_never_flagged_while_one_runs(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        drafted = await _server(db, tenant)
        served = await _server(db, tenant)
        idle_binder = await _server(db, tenant)
        archived_binder = await _server(db, tenant)
        running = await _binding(db, await tenant.agent(created_days=200), drafted)
        await _ran(db, tenant, running, days_ago=5)
        serving = await tenant.agent(created_days=200)
        await _served(db, tenant, serving, served)
        await _ran(db, tenant, serving, days_ago=5)
        idle = await _binding(db, await tenant.agent(created_days=200), idle_binder)
        gone = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=3)
        await _served(db, tenant, gone, archived_binder)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, drafted.id, "mcp_unused") is None
        assert await _finding(db, served.id, "mcp_unused") is None
        assert await _finding(db, idle.id, "no_history") is not None
        assert await _finding(db, idle_binder.id, "mcp_unused") is None
        alone = await _finding(db, archived_binder.id, "mcp_unused")
        assert alone is not None
        assert alone.params["agents"] == 0

    async def test_an_agent_testing_against_a_server_holds_it_like_a_binding(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        sandbox = await _server(db, tenant)
        production = await _server(db, tenant)
        agent = await _binding(db, await tenant.agent(created_days=200), production)
        await _ran(db, tenant, agent, days_ago=5)
        version = AgentVersion(
            agent_id=agent.id, organization_id=tenant.org.id, version=1, spec=agent.draft_spec
        )
        db.add(version)
        await db.flush()
        staging = AgentEnvironment(
            organization_id=tenant.org.id, agent_id=agent.id, name="staging", version_id=version.id
        )
        db.add(staging)
        await db.flush()
        db.add(
            AgentEnvironmentConnection(
                organization_id=tenant.org.id,
                environment_id=staging.id,
                kind="mcp",
                production_id=production.id,
                test_connection_id=sandbox.id,
            )
        )
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, sandbox.id, "mcp_unused") is None

    async def test_a_server_a_routine_watch_or_published_workflow_holds_is_never_flagged(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        by_routine = await _server(db, tenant)
        by_watch = await _server(db, tenant)
        by_workflow = await _server(db, tenant)
        by_draft_workflow = await _server(db, tenant)
        agent = await tenant.agent(created_days=200)
        db.add(
            AgentTrigger(
                organization_id=tenant.org.id,
                agent_id=agent.id,
                created_by_user_id=tenant.owner.user_id,
                is_active=True,
                schedule_kind="interval",
                interval_seconds=300,
                prompt="summarise",
                next_fire_at=datetime.now(UTC) + timedelta(hours=1),
                connection_id=by_routine.id,
            )
        )
        db.add(
            Watch(
                organization_id=tenant.org.id,
                user_id=tenant.owner.user_id,
                connection_id=by_watch.id,
                title="Reviews",
                instructions="Pull requests waiting on me.",
                exclusions=[],
                interval_minutes=60,
                is_active=True,
                next_run_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        await db.flush()
        await _workflow(db, tenant, by_workflow, status="published")
        await _workflow(db, tenant, by_draft_workflow, status="draft")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        for held in (by_routine, by_watch, by_workflow):
            assert await _finding(db, held.id, "mcp_unused") is None
        assert await _finding(db, by_draft_workflow.id, "mcp_unused") is not None

    async def test_outage_alerts_are_counted_once_per_outage_in_thirty_days(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        server = await _server(db, tenant)
        await _outage(db, tenant, server, days_ago=3, recipients=2)
        await _outage(db, tenant, server, days_ago=20, recipients=1)
        await _outage(db, tenant, server, days_ago=40, recipients=1)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, server.id, "mcp_unused")
        assert flagged is not None
        assert flagged.params["outage_alerts"] == 2

    async def test_a_disabled_type_raises_nothing(self, db: AsyncSession, tenant: Tenant) -> None:
        server = await _server(db, tenant)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {"mcp_connection": {"enabled": False, "days": 60}}
            ),
        )

        await service.compute(tenant.org.id, now=NOW)

        assert await _finding(db, server.id, "mcp_unused") is None


class TestArchivedLong:
    async def test_an_archived_server_nothing_holds_is_suggested_for_deletion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        loose = await _server(db, tenant, archived_days=200)
        bound = await _server(db, tenant, archived_days=200)
        held = await _server(db, tenant, archived_days=200)
        recent = await _server(db, tenant, archived_days=100)
        await _binding(db, await tenant.agent(created_days=0), bound)
        await _workflow(db, tenant, held, status="published")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, loose.id, "archived_long") is not None
        assert await _finding(db, bound.id, "archived_long") is None
        assert await _finding(db, held.id, "archived_long") is None
        assert await _finding(db, recent.id, "archived_long") is None
        assert await _finding(db, loose.id, "mcp_unused") is None


class TestVisibility:
    async def test_a_server_reaches_only_those_who_may_manage_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        builder = await tenant.person("builder")
        everyone = await _server(db, tenant, label="Team wiki")
        narrowed = await _server(db, tenant, visibility=Visibility.TEAM.value)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        service = HousekeepingService(db)

        def seen(items: list) -> set[uuid.UUID]:
            return {finding.resource_id for finding in items}

        owner_sees = seen((await service.findings(tenant.owner)).items)
        builder_sees = seen((await service.findings(builder)).items)
        member_sees = seen((await service.findings(member)).items)

        assert {everyone.id, narrowed.id} <= owner_sees
        listed = (await service.findings(tenant.owner, resource_type="mcp_connection")).items
        assert {(f.resource_id, f.resource_name) for f in listed} == {
            (everyone.id, "Team wiki"),
            (narrowed.id, narrowed.name),
        }
        assert everyone.id in builder_sees
        assert narrowed.id not in builder_sees
        assert not {everyone.id, narrowed.id} & member_sees

    async def test_another_organizations_server_is_never_judged(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        theirs = await _server(db, other)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, theirs.id, "mcp_unused") is None


class TestUsage:
    async def test_a_servers_usage_names_its_agents_and_what_holds_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        server = await _server(db, tenant)
        await _called(db, tenant, server, days_ago=5)
        agent = await _binding(db, await tenant.agent(created_days=0), server)
        await _workflow(db, tenant, server, status="published")
        await _outage(db, tenant, server, days_ago=2, recipients=1)

        usage = await HousekeepingService(db).usage(tenant.owner, "mcp_connection", server.id)

        assert usage.last_used_at == _days_ago(5)
        assert usage.cost_30d_usd is None
        assert [(d.resource_type, d.resource_id) for d in usage.dependants] == [("agent", agent.id)]
        assert usage.mcp is not None
        assert (usage.mcp.checks_per_day, usage.mcp.outage_alerts_30d) == (96, 1)
        assert (usage.mcp.routines, usage.mcp.watches, usage.mcp.workflows) == (0, 0, 1)


class TestArchivedConnectionsOfAnAgent:
    async def test_a_reader_without_mcp_manage_learns_only_the_agents_archived_connections(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        assert not PrincipalService.holds(member, Perm.MCP_MANAGE)
        other = await Tenant(db).setup()
        live = await _server(db, tenant)
        first = await _server(db, tenant, archived_days=3)
        theirs = await _server(db, other, archived_days=3)
        second = await _server(db, tenant, archived_days=1)
        await _server(db, tenant, archived_days=1)
        agent = await tenant.agent(owner=member)
        agent.draft_spec = AgentSpec(name="Support").model_dump(mode="json") | {
            "mcp_servers": [
                {"account": "organization", "connection_id": str(server.id)}
                for server in (live, first, theirs, second)
            ]
        }
        await db.flush()

        archived = await AgentRegistryService(db).archived_connections(member, agent.id)

        assert [(row.id, row.name) for row in archived] == [
            (first.id, first.name),
            (second.id, second.name),
        ]
        with pytest.raises(NotFoundError):
            await AgentRegistryService(db).archived_connections(other.owner, agent.id)
