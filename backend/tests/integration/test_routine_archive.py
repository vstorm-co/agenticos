"""Archived routines and watches, and when each stopped, against a real database.

What a mock cannot show: that the row trigger keeps `paused_at` whichever writer
turned a routine off, that the check refuses an archived row left running, that
neither heartbeat claims an archived row, and that archive and restore move a
routine between the listings, its provider hook and its month's budget.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName
from app.db.locks import LockScope
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import RunSurface
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.db.models.watch import Watch
from app.repositories import agent_run_repo, agent_trigger_repo
from app.repositories import watch as watch_repo
from app.schemas.agent_trigger import TriggerUpdate
from app.schemas.routine_access import RoutineAccessUpdate
from app.services.agent_trigger import AgentTriggerService
from app.services.portals.base import RegisteredWebhook
from app.services.watches import MAX_WATCHES

pytestmark = pytest.mark.anyio


async def _org(db: AsyncSession) -> tuple[Organization, User]:
    user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    org = Organization(name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="owner"))
    await db.flush()
    return org, user


async def _agent(db: AsyncSession, org: Organization, user: User) -> Agent:
    agent = Agent(
        organization_id=org.id,
        name="Nightly",
        created_by_user_id=user.id,
        slug=f"a-{uuid.uuid4().hex[:8]}",
        draft_spec={"name": "Nightly"},
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        agent_id=agent.id, organization_id=org.id, version=1, spec={"name": "Nightly"}
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    return agent


async def _connection(db: AsyncSession, org: Organization) -> McpConnection:
    connection = McpConnection(
        scope="org",
        organization_id=org.id,
        name=f"conn-{uuid.uuid4().hex[:8]}",
        url="https://mcp.example.com/sse",
        secret_key_version=1,
    )
    db.add(connection)
    await db.flush()
    return connection


async def _trigger(db: AsyncSession, org: Organization, agent: Agent, user: User, **fields):
    defaults: dict[str, object] = {
        "organization_id": org.id,
        "agent_id": agent.id,
        "created_by_user_id": user.id,
        "is_active": True,
        "schedule_kind": "interval",
        "interval_seconds": 300,
        "prompt": "summarise the day",
        "next_fire_at": datetime.now(UTC) - timedelta(seconds=1),
    }
    trigger = AgentTrigger(**(defaults | fields))
    db.add(trigger)
    await db.flush()
    return trigger


async def _watch(db: AsyncSession, org: Organization, user: User, **fields) -> Watch:
    connection = await _connection(db, org)
    defaults: dict[str, object] = {
        "organization_id": org.id,
        "user_id": user.id,
        "connection_id": connection.id,
        "title": "Reviews",
        "instructions": "Pull requests waiting on me.",
        "exclusions": [],
        "interval_minutes": 60,
        "is_active": True,
        "next_run_at": datetime.now(UTC) - timedelta(seconds=1),
    }
    watch = Watch(**(defaults | fields))
    db.add(watch)
    await db.flush()
    return watch


def _owner(org: Organization, user: User) -> AuthContext:
    return AuthContext(user_id=user.id, organization_id=org.id, role=OrgRoleName.OWNER.value)


async def _paused_at(db: AsyncSession, model: type[AgentTrigger] | type[Watch], row_id):
    return await db.scalar(select(model.paused_at).where(model.id == row_id))


class TestTheDatabaseKeepsPausedAt:
    @pytest.mark.parametrize("kind", ["trigger", "watch"])
    async def test_every_writer_stopping_a_routine_records_when_and_running_clears_it(
        self, db: AsyncSession, kind: str
    ):
        org, user = await _org(db)
        if kind == "trigger":
            row = await _trigger(db, org, await _agent(db, org, user), user)
            model: type[AgentTrigger] | type[Watch] = AgentTrigger
        else:
            row = await _watch(db, org, user)
            model = Watch
        row_id = row.id
        assert row.paused_at is None

        row.is_active = False
        await db.flush()
        stopped = row.paused_at
        assert stopped is not None

        # A bulk statement that never loads the row is a writer too.
        await db.execute(update(model).where(model.id == row_id).values(is_active=True))
        assert await _paused_at(db, model, row_id) is None
        await db.execute(update(model).where(model.id == row_id).values(is_active=False))
        assert await _paused_at(db, model, row_id) is not None

    async def test_a_routine_created_off_is_paused_from_its_creation(self, db: AsyncSession):
        org, user = await _org(db)
        trigger = await _trigger(db, org, await _agent(db, org, user), user, is_active=False)
        assert trigger.paused_at is not None


class TestAnArchivedRowIsNeverLive:
    async def test_the_check_refuses_an_archived_routine_left_running(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await _trigger(db, org, agent, user, archived_at=datetime.now(UTC))

    async def test_the_check_refuses_an_archived_watch_left_running(self, db: AsyncSession):
        org, user = await _org(db)
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await _watch(db, org, user, archived_at=datetime.now(UTC))

    async def test_neither_heartbeat_claims_an_archived_row(self, db: AsyncSession):
        org, user = await _org(db)
        now = datetime.now(UTC)
        archived = await _trigger(
            db, org, await _agent(db, org, user), user, is_active=False, archived_at=now
        )
        watch = await _watch(db, org, user, is_active=False, archived_at=now)

        claimed = [row.id for row, _ in await agent_trigger_repo.claim_due(db, now=now)]
        watched = [row.id for row in await watch_repo.claim_due(db, now=now, limit=100)]

        assert archived.id not in claimed
        assert watch.id not in watched

    async def test_a_watch_listing_leaves_archived_ones_out_unless_asked(self, db: AsyncSession):
        org, user = await _org(db)
        kept = await _watch(db, org, user)
        archived = await _watch(db, org, user, is_active=False, archived_at=datetime.now(UTC))

        default = await watch_repo.list_own(db, organization_id=org.id, user_id=user.id)
        everything = await watch_repo.list_own(
            db, organization_id=org.id, user_id=user.id, include_archived=True
        )

        assert [row.id for row in default] == [kept.id]
        assert {row.id for row in everything} == {kept.id, archived.id}


async def test_archived_watches_leave_room_under_the_limit_and_paused_ones_do_not(
    db: AsyncSession,
):
    org, user = await _org(db)
    for _ in range(MAX_WATCHES):
        await _watch(db, org, user, is_active=False, archived_at=datetime.now(UTC))
    paused = await _watch(db, org, user, is_active=False)

    counted = await watch_repo.list_own(db, organization_id=org.id, user_id=user.id)

    # A paused watch can be resumed without asking again, so it holds its place.
    assert [watch.id for watch in counted] == [paused.id]


class TestArchivingARoutine:
    @pytest.mark.parametrize("change", ["pause", "archive"])
    async def test_a_change_takes_the_housekeeping_lock_before_the_routines_row(
        self, db: AsyncSession, change: str
    ):
        """Auto-pause pauses routines while it holds the housekeeping lock, so a change
        that locked the routine first and reconsidered it after could deadlock with it."""
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        trigger = await _trigger(db, org, agent, user)
        ctx = _owner(org, user)
        service = AgentTriggerService(db)
        statements: list[tuple[str, tuple[object, ...]]] = []

        def record(_conn, _cursor, statement, parameters, _context, _executemany) -> None:
            values = parameters.values() if isinstance(parameters, dict) else parameters
            statements.append((statement, tuple(values or ())))

        connection = (await db.connection()).sync_connection
        assert connection is not None
        event.listen(connection, "before_cursor_execute", record)
        try:
            if change == "pause":
                await service.update(ctx, agent.id, trigger.id, TriggerUpdate(is_active=False))
            else:
                await service.archive(ctx, agent.id, trigger.id)
        finally:
            event.remove(connection, "before_cursor_execute", record)

        housekeeping = next(
            index
            for index, (statement, values) in enumerate(statements)
            if "pg_advisory_xact_lock" in statement
            and LockScope.HOUSEKEEPING_PER_ORGANIZATION.value in values
        )
        row = next(
            index
            for index, (statement, _) in enumerate(statements)
            if "agent_triggers" in statement and "FOR UPDATE" in statement
        )
        assert housekeeping < row

    async def test_archive_hides_it_and_restore_brings_it_back_paused(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        trigger = await _trigger(db, org, agent, user, consecutive_failures=2)
        ctx = _owner(org, user)
        service = AgentTriggerService(db)

        archived = await service.archive(ctx, agent.id, trigger.id)
        again = await service.archive(ctx, agent.id, trigger.id)
        listed = await service.list_for_agent(ctx, agent.id)
        everything = await service.list_for_agent(ctx, agent.id, include_archived=True)
        org_listed, org_total = await service.list_for_organization(ctx)
        org_everything, _ = await service.list_for_organization(ctx, include_archived=True)

        assert archived.is_active is False and archived.archived_at is not None
        assert archived.paused_at is not None
        assert again.archived_at == archived.archived_at
        assert listed == [] and org_listed == [] and org_total == 0
        assert [read.id for read in everything] == [trigger.id]
        assert [read.id for read in org_everything] == [trigger.id]

        restored = await service.unarchive(ctx, agent.id, trigger.id)

        assert restored.archived_at is None
        assert restored.is_active is False
        assert restored.consecutive_failures == 0
        assert restored.auto_stopped_at is None
        assert [read.id for read in await service.list_for_agent(ctx, agent.id)] == [trigger.id]

    async def test_an_archived_routine_refuses_edits_and_run_now_until_restored(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        trigger = await _trigger(db, org, agent, user)
        ctx = _owner(org, user)
        service = AgentTriggerService(db)
        await service.archive(ctx, agent.id, trigger.id)

        with pytest.raises(BadRequestError):
            await service.update(ctx, agent.id, trigger.id, TriggerUpdate(is_active=True))
        with pytest.raises(BadRequestError):
            await service.run_now(ctx, agent.id, trigger.id)

    async def test_no_write_reaches_an_archived_routine_but_restore_and_delete(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        trigger = await _trigger(db, org, agent, user)
        ctx = _owner(org, user)
        service = AgentTriggerService(db)
        await service.archive(ctx, agent.id, trigger.id)

        for write in (
            service.set_access(
                ctx, agent.id, trigger.id, RoutineAccessUpdate(review_token="0" * 64)
            ),
            service.rotate_secret(ctx, agent.id, trigger.id),
        ):
            with pytest.raises(BadRequestError):
                await write

    @pytest.mark.parametrize("kind", ["trigger", "watch"])
    async def test_restore_dates_the_pause_from_the_restore(self, db: AsyncSession, kind: str):
        org, user = await _org(db)
        long_ago = datetime.now(UTC) - timedelta(days=40)
        if kind == "trigger":
            row = await _trigger(
                db, org, await _agent(db, org, user), user, is_active=False, archived_at=long_ago
            )
            model: type[AgentTrigger] | type[Watch] = AgentTrigger
        else:
            row = await _watch(db, org, user, is_active=False, archived_at=long_ago)
            model = Watch
        row_id = row.id
        await db.execute(update(model).where(model.id == row_id).values(paused_at=long_ago))

        await db.execute(update(model).where(model.id == row_id).values(archived_at=None))

        paused = await _paused_at(db, model, row_id)
        assert paused is not None and paused > long_ago + timedelta(days=39)

    async def test_restoring_one_that_is_not_archived_is_refused(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        trigger = await _trigger(db, org, agent, user)
        with pytest.raises(BadRequestError):
            await AgentTriggerService(db).unarchive(_owner(org, user), agent.id, trigger.id)

    async def test_another_organization_cannot_archive_or_restore_it(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        trigger = await _trigger(db, org, agent, user)
        other, stranger = await _org(db)
        service = AgentTriggerService(db)

        with pytest.raises(NotFoundError):
            await service.archive(_owner(other, stranger), agent.id, trigger.id)
        with pytest.raises(NotFoundError):
            await service.unarchive(_owner(other, stranger), agent.id, trigger.id)
        assert (await agent_trigger_repo.get_by_id(db, trigger.id, fresh=True)).archived_at is None

    async def test_a_member_who_did_not_create_it_cannot_archive_it(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        trigger = await _trigger(db, org, agent, user)
        member = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
        db.add(member)
        await db.flush()
        db.add(OrganizationMember(organization_id=org.id, user_id=member.id, role="member"))
        await db.flush()
        ctx = AuthContext(user_id=member.id, organization_id=org.id, role=OrgRoleName.MEMBER.value)

        with pytest.raises(NotFoundError):
            await AgentTriggerService(db).archive(ctx, agent.id, trigger.id)

    async def test_its_provider_hook_goes_with_the_archive_and_comes_back_on_restore(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        connection = await _connection(db, org)
        trigger = await _trigger(
            db,
            org,
            agent,
            user,
            trigger_type="event",
            interval_seconds=None,
            next_fire_at=None,
            event_source="github",
            event_config={"event": "issues", "ignore_login": "acme-bot"},
            event_secret_encrypted="sealed",
            secret_key_version=1,
            connection_id=connection.id,
            portal_key="github",
            delivery_mode="auto_webhook",
            provider_webhook_id="hook-1",
            provider_target="acme/repo",
        )
        ctx = _owner(org, user)
        service = AgentTriggerService(db)
        adapter = MagicMock(
            delete_webhook=AsyncMock(),
            register_webhook=AsyncMock(
                return_value=RegisteredWebhook(provider_webhook_id="hook-2")
            ),
        )
        service.connections = MagicMock(webhook_access_token=AsyncMock(return_value="token"))

        with (
            patch("app.services.agent_trigger.portals.get_adapter", return_value=adapter),
            patch.object(service, "_unseal_event_secret", return_value="secret"),
        ):
            archived = await service.archive(ctx, agent.id, trigger.id)
            assert archived.delivery_mode == "manual"
            assert adapter.delete_webhook.await_args.kwargs["provider_webhook_id"] == "hook-1"
            row = await agent_trigger_repo.get_by_id(db, trigger.id, fresh=True)
            assert row.provider_webhook_id is None
            assert row.provider_target == "acme/repo"

            restored = await service.unarchive(ctx, agent.id, trigger.id)

        assert restored.delivery_mode == "auto_webhook"
        assert restored.is_active is False
        assert adapter.register_webhook.await_args.kwargs["secret"] == "secret"
        assert adapter.register_webhook.await_args.kwargs["target"] == "acme/repo"
        row = await agent_trigger_repo.get_by_id(db, trigger.id, fresh=True)
        assert row.provider_webhook_id == "hook-2"

    async def test_a_hook_the_provider_did_not_remove_stays_recorded_and_is_not_doubled(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        connection = await _connection(db, org)
        trigger = await _trigger(
            db,
            org,
            agent,
            user,
            trigger_type="event",
            interval_seconds=None,
            next_fire_at=None,
            event_source="github",
            event_config={"event": "issues", "ignore_login": "acme-bot"},
            event_secret_encrypted="sealed",
            secret_key_version=1,
            connection_id=connection.id,
            portal_key="github",
            delivery_mode="auto_webhook",
            provider_webhook_id="hook-1",
            provider_target="acme/repo",
        )
        ctx = _owner(org, user)
        service = AgentTriggerService(db)
        adapter = MagicMock(
            delete_webhook=AsyncMock(side_effect=RuntimeError("provider down")),
            register_webhook=AsyncMock(),
        )
        service.connections = MagicMock(webhook_access_token=AsyncMock(return_value="token"))

        with patch("app.services.agent_trigger.portals.get_adapter", return_value=adapter):
            archived = await service.archive(ctx, agent.id, trigger.id)
            restored = await service.unarchive(ctx, agent.id, trigger.id)

        assert archived.archived_at is not None and archived.delivery_mode == "auto_webhook"
        assert restored.delivery_mode == "auto_webhook"
        adapter.register_webhook.assert_not_awaited()
        row = await agent_trigger_repo.get_by_id(db, trigger.id, fresh=True)
        assert row.provider_webhook_id == "hook-1"

    async def test_a_portal_that_no_longer_registers_hooks_restores_it_manual(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        connection = await _connection(db, org)
        trigger = await _trigger(
            db,
            org,
            agent,
            user,
            trigger_type="event",
            interval_seconds=None,
            next_fire_at=None,
            event_source="github",
            event_config={"event": "issues"},
            event_secret_encrypted="sealed",
            secret_key_version=1,
            connection_id=connection.id,
            portal_key="a-portal-since-removed",
            delivery_mode="manual",
            is_active=False,
            archived_at=datetime.now(UTC),
        )
        service = AgentTriggerService(db)
        service.connections = MagicMock(webhook_access_token=AsyncMock())

        restored = await service.unarchive(_owner(org, user), agent.id, trigger.id)

        assert restored.delivery_mode == "manual"
        service.connections.webhook_access_token.assert_not_awaited()

    async def test_a_provider_that_refuses_the_restore_leaves_it_manual(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        connection = await _connection(db, org)
        trigger = await _trigger(
            db,
            org,
            agent,
            user,
            trigger_type="event",
            interval_seconds=None,
            next_fire_at=None,
            event_source="github",
            event_config={"event": "issues", "ignore_login": "acme-bot"},
            event_secret_encrypted="sealed",
            secret_key_version=1,
            connection_id=connection.id,
            portal_key="github",
            delivery_mode="manual",
            provider_target="acme/repo",
            is_active=False,
            archived_at=datetime.now(UTC),
        )
        service = AgentTriggerService(db)
        service.connections = MagicMock(webhook_access_token=AsyncMock(return_value=None))

        with patch.object(service, "_unseal_event_secret", return_value="secret"):
            restored = await service.unarchive(_owner(org, user), agent.id, trigger.id)

        assert restored.delivery_mode == "manual"
        assert restored.archived_at is None

    async def test_a_connection_the_restorer_cannot_reach_restores_it_manual(
        self, db: AsyncSession
    ):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        connection = await _connection(db, org)
        trigger = await _trigger(
            db,
            org,
            agent,
            user,
            trigger_type="event",
            interval_seconds=None,
            next_fire_at=None,
            event_source="github",
            event_config={"event": "issues", "ignore_login": "acme-bot"},
            event_secret_encrypted="sealed",
            secret_key_version=1,
            connection_id=connection.id,
            portal_key="github",
            delivery_mode="manual",
            provider_target="acme/repo",
            is_active=False,
            archived_at=datetime.now(UTC),
        )
        service = AgentTriggerService(db)
        service.connections = MagicMock(
            webhook_access_token=AsyncMock(
                side_effect=NotFoundError(message="MCP connection not found")
            )
        )

        with patch.object(service, "_unseal_event_secret", return_value="secret"):
            restored = await service.unarchive(_owner(org, user), agent.id, trigger.id)

        assert restored.delivery_mode == "manual"
        assert restored.archived_at is None
        row = await agent_trigger_repo.get_by_id(db, trigger.id, fresh=True)
        assert row.provider_webhook_id is None

    @pytest.mark.security
    async def test_restoring_restarts_the_months_budget(self, db: AsyncSession):
        org, user = await _org(db)
        agent = await _agent(db, org, user)
        trigger = await _trigger(
            db, org, agent, user, monthly_budget_usd=Decimal("5"), is_active=False
        )
        trigger.archived_at = datetime.now(UTC)
        await db.flush()
        run = await agent_run_repo.create_run(
            db,
            organization_id=org.id,
            agent_id=agent.id,
            agent_version_id=agent.current_version_id,
            user_id=user.id,
            conversation_id=None,
            surface=RunSurface.SCHEDULE.value,
            model_label="m",
            started_at=datetime.now(UTC) - timedelta(seconds=30),
        )
        run.cost_usd = Decimal("7")
        run.trigger_id = trigger.id
        run.routine_origin_id = trigger.id
        await db.flush()
        ctx = _owner(org, user)
        service = AgentTriggerService(db)

        before = await service.list_for_agent(ctx, agent.id, include_archived=True)
        restored = await service.unarchive(ctx, agent.id, trigger.id)
        stopped = await service._stop_for_monthly_budget(
            await agent_trigger_repo.get_by_id(db, trigger.id, fresh=True)
        )

        assert before[0].paused_for_budget is True
        assert restored.spent_this_month == Decimal("0")
        assert restored.paused_for_budget is False
        assert stopped is False
        # In one listing beside a routine never archived, each counts its own window.
        other = await _trigger(db, org, agent, user, monthly_budget_usd=Decimal("5"))
        spent = await agent_run_repo.create_run(
            db,
            organization_id=org.id,
            agent_id=agent.id,
            agent_version_id=agent.current_version_id,
            user_id=user.id,
            conversation_id=None,
            surface=RunSurface.SCHEDULE.value,
            model_label="m",
            started_at=datetime.now(UTC) - timedelta(seconds=30),
        )
        spent.cost_usd = Decimal("6")
        spent.trigger_id = other.id
        await db.flush()
        listed = {
            read.id: read.paused_for_budget for read in await service.list_for_agent(ctx, agent.id)
        }
        assert listed == {trigger.id: False, other.id: True}
