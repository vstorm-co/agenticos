"""A member's own MCP connection against a real database: suggested to its owner alone.

What a mock cannot show: that a call on a personal connection lands in the last-use
copy under the organization it was made in; that "not called" counts from when such
calls began to be recorded; that exactly one organization's pass raises the
suggestion; that a routine or watch in any organization, or an agent the owner ran
that binds the service to their own account, holds it; and that nobody but its owner,
signed in themselves, ever sees it - not an administrator of any organization.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.audit import set_impersonator
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import AgentVersion
from app.db.models.agent_run import RunSurface
from app.db.models.deployment_settings import DeploymentSettings
from app.db.models.housekeeping import HousekeepingFinding, HousekeepingMute
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_last_use import (
    PERSONAL_MCP_TRACKING_STARTED,
    ResourceLastUse,
    UsageAggregation,
)
from app.db.models.watch import Watch
from app.repositories import agent_run_repo, conversation_repo
from app.repositories.housekeeping import Membership, RecordedUse
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService
from app.services.housekeeping.personal_mcp import _judging
from app.services.usage import UsageService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago

pytestmark = pytest.mark.anyio

RULE = "mcp_personal_unused"


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    tenant = await Tenant(db).setup()
    await _tracking(db, days_ago=1000)
    return tenant


async def _tracking(db: AsyncSession, *, days_ago: int | None) -> None:
    await db.execute(
        delete(UsageAggregation).where(UsageAggregation.name == PERSONAL_MCP_TRACKING_STARTED)
    )
    if days_ago is not None:
        db.add(
            UsageAggregation(
                name=PERSONAL_MCP_TRACKING_STARTED, aggregated_through=_days_ago(days_ago)
            )
        )
    await db.flush()


async def _own(
    db: AsyncSession,
    person: AuthContext,
    *,
    created_days: int = 200,
    archived_days: int | None = None,
    **fields: object,
) -> McpConnection:
    connection = McpConnection(
        **(
            {
                "scope": "user",
                "organization_id": None,
                "user_id": person.user_id,
                "name": f"own-{uuid.uuid4().hex[:8]}",
                "url": "https://mcp.example.com/mcp",
                "secret_key_version": 1,
                "catalog_key": "wiki",
            }
            | fields
        )
    )
    db.add(connection)
    await db.flush()
    connection.created_at = _days_ago(created_days)
    connection.archived_at = None if archived_days is None else _days_ago(archived_days)
    await db.flush()
    return connection


async def _called(
    db: AsyncSession, organization: Organization, connection: McpConnection, *, days_ago: int
) -> None:
    db.add(
        ResourceLastUse(
            organization_id=organization.id,
            resource_type="mcp_connection",
            resource_id=connection.id,
            last_used_at=_days_ago(days_ago),
        )
    )
    await db.flush()


async def _join(tenant: Tenant, person: AuthContext, *, role: str = "member") -> AuthContext:
    tenant.db.add(
        OrganizationMember(organization_id=tenant.org.id, user_id=person.user_id, role=role)
    )
    await tenant.db.flush()
    return AuthContext(user_id=person.user_id, organization_id=tenant.org.id, role=role)


async def _findings(
    db: AsyncSession, resource_id: uuid.UUID, rule: str
) -> list[HousekeepingFinding]:
    rows = await db.scalars(
        select(HousekeepingFinding).where(
            HousekeepingFinding.resource_id == resource_id,
            HousekeepingFinding.rule == rule,
            HousekeepingFinding.closed_at.is_(None),
        )
    )
    return list(rows.all())


async def _finding(
    db: AsyncSession, resource_id: uuid.UUID, rule: str = RULE
) -> HousekeepingFinding | None:
    found = await _findings(db, resource_id, rule)
    return found[0] if found else None


async def _ran_binding(
    db: AsyncSession,
    tenant: Tenant,
    person: AuthContext,
    catalog_key: str,
    *,
    days_ago: int,
    surface: RunSurface = RunSurface.WEB,
) -> None:
    """`person` ran an agent whose version binds `catalog_key` to each person's own account."""
    agent = await tenant.agent(created_days=300)
    version = AgentVersion(
        agent_id=agent.id,
        organization_id=tenant.org.id,
        version=1,
        spec=AgentSpec(name="Helper").model_dump(mode="json")
        | {"mcp_servers": [{"account": "personal", "catalog_key": catalog_key}]},
    )
    db.add(version)
    await db.flush()
    await agent_run_repo.create_run(
        db,
        organization_id=tenant.org.id,
        agent_id=agent.id,
        agent_version_id=version.id,
        user_id=person.user_id,
        conversation_id=None,
        surface=surface.value,
        model_label=None,
        started_at=_days_ago(days_ago),
    )


class TestMcpPersonalUnused:
    async def test_an_own_connection_its_owner_stopped_calling_is_suggested_to_them(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        never = await _own(db, member, created_days=200)
        lapsed = await _own(db, member, catalog_key=None)
        recent = await _own(db, member)
        fresh = await _own(db, member, created_days=10)
        await _called(db, tenant.org, lapsed, days_ago=90)
        await _called(db, tenant.org, recent, days_ago=10)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, never.id)
        assert flagged is not None
        assert flagged.owner_user_id == member.user_id
        assert flagged.reason_key == "personal_not_called"
        assert flagged.params == {
            "since": _days_ago(200).isoformat(),
            "days": 200,
            "last_called_at": None,
            "server_key": "wiki",
        }
        stale = await _finding(db, lapsed.id)
        assert stale is not None
        assert stale.params["last_called_at"] == _days_ago(90).isoformat()
        assert stale.params["server_key"] is None
        assert await _finding(db, recent.id) is None
        assert await _finding(db, fresh.id) is None

    async def test_calls_count_from_when_they_began_to_be_recorded(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        connection = await _own(db, tenant.owner, created_days=500)
        service = HousekeepingService(db)

        await _tracking(db, days_ago=None)
        await service.compute(tenant.org.id, now=NOW)
        assert await _finding(db, connection.id) is None

        await _tracking(db, days_ago=30)
        await service.compute(tenant.org.id, now=NOW)
        assert await _finding(db, connection.id) is None

        await _tracking(db, days_ago=61)
        await service.compute(tenant.org.id, now=NOW)
        flagged = await _finding(db, connection.id)
        assert flagged is not None
        assert flagged.params["since"] == _days_ago(61).isoformat()

    async def test_a_routine_or_watch_reading_it_in_any_organization_holds_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        watched = await _own(db, tenant.owner)
        routed = await _own(db, tenant.owner)
        paused = await _own(db, tenant.owner)
        db.add_all(
            [
                Watch(
                    organization_id=other.org.id,
                    user_id=tenant.owner.user_id,
                    connection_id=connection.id,
                    title="Reviews",
                    instructions="Pull requests waiting on me.",
                    exclusions=[],
                    interval_minutes=60,
                    is_active=active,
                    next_run_at=NOW,
                )
                for connection, active in ((watched, True), (paused, False))
            ]
        )
        await db.flush()
        await other.routine(await other.agent(), connection_id=routed.id, is_active=True)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, watched.id) is None
        assert await _finding(db, routed.id) is None
        assert await _finding(db, paused.id) is not None

    async def test_an_agent_its_owner_ran_that_binds_the_service_to_their_account_holds_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        bound = await _own(db, member, catalog_key="wiki")
        tested = await _own(db, member, catalog_key="tracker")
        someone_elses = await _own(db, member, catalog_key="notes")
        long_ago = await _own(db, member, catalog_key="mail")
        await _ran_binding(db, tenant, member, "wiki", days_ago=10)
        await _ran_binding(db, tenant, member, "tracker", days_ago=10, surface=RunSurface.EVAL)
        await _ran_binding(db, tenant, tenant.owner, "notes", days_ago=10)
        await _ran_binding(db, tenant, member, "mail", days_ago=90)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, bound.id) is None
        for connection in (tested, someone_elses, long_ago):
            assert await _finding(db, connection.id) is not None

    async def test_a_switched_off_type_and_an_account_connection_raise_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        mailbox = await _own(db, tenant.owner, purpose="account", account_email="me@example.com")
        server = await _own(db, tenant.owner)
        service = HousekeepingService(db)

        await service.compute(tenant.org.id, now=NOW)
        assert await _finding(db, mailbox.id) is None
        assert await _finding(db, server.id) is not None

        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {"mcp_connection": {"enabled": False, "days": 60}}
            ),
        )
        await service.compute(tenant.org.id, now=NOW)
        assert await _finding(db, server.id) is None


class TestWhichOrganization:
    async def test_the_organization_of_its_latest_use_raises_it_once(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        await _join(other, tenant.owner)
        connection = await _own(db, tenant.owner)
        await _called(db, tenant.org, connection, days_ago=90)
        await _called(db, other.org, connection, days_ago=70)
        service = HousekeepingService(db)

        await service.compute(tenant.org.id, now=NOW)
        await service.compute(other.org.id, now=NOW)

        found = await _findings(db, connection.id, RULE)
        assert [finding.organization_id for finding in found] == [other.org.id]
        assert found[0].params["last_called_at"] == _days_ago(70).isoformat()

    async def test_never_where_it_moved_to_hides_it_there_and_keeps_the_first_choice(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        there = await _join(other, tenant.owner)
        connection = await _own(db, tenant.owner)
        await _called(db, tenant.org, connection, days_ago=90)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        await service.mute(tenant.owner, "mcp_connection", connection.id)
        await _called(db, other.org, connection, days_ago=70)
        await service.compute(tenant.org.id, now=NOW)
        await service.compute(other.org.id, now=NOW)
        assert [f.resource_id for f in (await service.findings(there)).items] == [connection.id]

        await service.mute(there, "mcp_connection", connection.id)

        assert (await service.findings(there)).items == []
        await service.unmute(there, "mcp_connection", connection.id)
        assert [f.resource_id for f in (await service.findings(there)).items] == [connection.id]
        muted_in = (await db.scalars(select(HousekeepingMute.organization_id))).all()
        assert muted_in == [tenant.org.id]

    async def test_a_use_where_the_owner_no_longer_belongs_does_not_decide_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        left = await Tenant(db).setup()
        connection = await _own(db, tenant.owner)
        await _called(db, left.org, connection, days_ago=70)
        service = HousekeepingService(db)

        await service.compute(tenant.org.id, now=NOW)
        await service.compute(left.org.id, now=NOW)

        found = await _findings(db, connection.id, RULE)
        assert [finding.organization_id for finding in found] == [tenant.org.id]

    async def test_with_no_use_the_deployments_default_organization_raises_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        default = await Tenant(db).setup()
        await _join(default, tenant.owner)
        db.add(DeploymentSettings(singleton=True, default_organization_id=default.org.id))
        await db.flush()
        connection = await _own(db, tenant.owner)
        service = HousekeepingService(db)

        await service.compute(tenant.org.id, now=NOW)
        await service.compute(default.org.id, now=NOW)

        found = await _findings(db, connection.id, RULE)
        assert [finding.organization_id for finding in found] == [default.org.id]

    def test_without_a_use_or_the_default_their_own_organization_then_the_first_joined(
        self,
    ) -> None:
        person, first, own, later, default = (uuid.uuid4() for _ in range(5))
        joined = datetime(2026, 1, 1, tzinfo=UTC)
        memberships = [
            Membership(person, first, joined, own_personal=False),
            Membership(person, own, joined + timedelta(days=5), own_personal=True),
            Membership(person, later, joined + timedelta(days=9), own_personal=False),
        ]
        elsewhere = [RecordedUse(uuid.uuid4(), uuid.uuid4(), joined)]

        assert _judging(elsewhere, memberships, default) == own
        assert _judging([], memberships[::2], default) == first
        assert _judging([], memberships, later) == later
        assert _judging([], [], default) is None


class TestArchivedLong:
    async def test_an_own_connection_archived_long_ago_is_suggested_for_deletion_to_its_owner(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        loose = await _own(db, member, archived_days=200)
        recent = await _own(db, member, archived_days=100)
        held = await _own(db, member, archived_days=200)
        await tenant.routine(await tenant.agent(), connection_id=held.id, is_active=True)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, loose.id, "archived_long")
        assert flagged is not None
        assert flagged.owner_user_id == member.user_id
        assert await _finding(db, recent.id, "archived_long") is None
        assert await _finding(db, held.id, "archived_long") is None
        assert await _finding(db, loose.id) is None


class TestOnlyItsOwner:
    async def test_the_suggestion_reaches_its_owner_alone_in_any_organization(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        member = await tenant.person("member")
        elsewhere = await _join(other, member)
        admin = await tenant.person("admin")
        their_admin = await other.person("admin")
        unused = await _own(db, member, label="My wiki")
        archived = await _own(db, member, archived_days=200)
        await _called(db, tenant.org, unused, days_ago=90)
        await _called(db, tenant.org, archived, days_ago=300)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        await service.compute(other.org.id, now=NOW)
        ids = {unused.id, archived.id}

        mine = (await service.findings(member, resource_type="mcp_connection")).items
        assert {(f.resource_id, f.personal) for f in mine} == {(i, True) for i in ids}
        assert {f.resource_name for f in mine} == {"My wiki", archived.name}
        usage = await service.usage(member, "mcp_connection", unused.id)
        assert usage.last_used_at == _days_ago(90)
        assert usage.mcp is None

        key = replace(member, api_key_id=uuid.uuid4(), key_scopes=frozenset({Perm.MCP_MANAGE}))
        assert not ids & {f.resource_id for f in (await service.findings(elsewhere)).items}
        for stranger in (tenant.owner, admin, other.owner, their_admin, key):
            assert not ids & {f.resource_id for f in (await service.findings(stranger)).items}
            with pytest.raises(NotFoundError):
                await service.usage(stranger, "mcp_connection", unused.id)
        with pytest.raises(NotFoundError):
            await service.snooze(tenant.owner, mine[0].id, "1w")

        set_impersonator(uuid.uuid4())
        try:
            assert not ids & {f.resource_id for f in (await service.findings(member)).items}
            with pytest.raises(NotFoundError):
                await service.snooze(member, mine[0].id, "1w")
        finally:
            set_impersonator(None)


class TestLastUse:
    async def test_a_call_on_an_own_connection_is_copied_under_the_organization_it_was_made_in(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        connection = await _own(db, tenant.owner)
        agent = await tenant.agent()
        conversation = await conversation_repo.create_conversation(
            db, organization_id=tenant.org.id, user_id=tenant.owner.user_id
        )
        run = await agent_run_repo.create_run(
            db,
            organization_id=tenant.org.id,
            agent_id=agent.id,
            agent_version_id=None,
            user_id=tenant.owner.user_id,
            conversation_id=conversation.id,
            surface=RunSurface.WEB.value,
            model_label=None,
            started_at=_days_ago(2),
        )
        message = await conversation_repo.create_message(
            db, conversation_id=conversation.id, role="assistant", content="", run_id=run.id
        )
        await conversation_repo.create_tool_call(
            db,
            message_id=message.id,
            tool_call_id=uuid.uuid4().hex,
            tool_name="search_pages",
            args={},
            started_at=_days_ago(2),
            mcp_connection_id=connection.id,
        )

        await UsageService(db).aggregate(now=NOW + timedelta(seconds=1))

        row = await db.scalar(
            select(ResourceLastUse).where(ResourceLastUse.resource_id == connection.id)
        )
        assert row is not None
        assert (row.organization_id, row.last_used_at) == (tenant.org.id, _days_ago(2))
        assert row.last_used_by_user_id == tenant.owner.user_id

    async def test_an_unused_own_connection_counts_from_the_personal_tracking_start(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        connection = await _own(db, tenant.owner, created_days=500)
        usage = UsageService(db)

        await _tracking(db, days_ago=30)
        uses = await usage.last_uses(tenant.org.id, "mcp_connection", [connection.id])
        assert uses[connection.id].unused_since == _days_ago(30)

        await _tracking(db, days_ago=None)
        uses = await usage.last_uses(tenant.org.id, "mcp_connection", [connection.id])
        assert uses[connection.id].unused_since == _days_ago(500)
