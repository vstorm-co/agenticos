"""Archiving an agent turns off what runs for it; restoring offers to turn it back on.

Against a real database, because what is checked is which rows changed: what
the preview listed is exactly what the archive turned off, nothing already off is
recorded, a restore brings routines and watches back paused and leaves the rest
off, and turning things on goes through each item's own checks.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_archive_stop import AgentArchiveStop
from app.db.models.agent_embed import AgentEmbed
from app.db.models.agent_environment import AgentEnvironment
from app.db.models.agent_exposure import AgentExposure
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.channel_bot import ChannelBot
from app.db.models.dataset import Dataset
from app.db.models.eval_suite import EvalSuite
from app.db.models.mcp_connection import McpConnection
from app.db.models.notification import Notification
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import ResourceGrant
from app.db.models.user import User
from app.db.models.watch import Watch
from app.repositories import agent_trigger_repo
from app.schemas.agent_archive import ArchiveStopEnable
from app.schemas.watch_sources import WatchSources
from app.services.agent_archive import AgentArchiveService
from app.services.agent_registry import AgentRegistryService
from app.services.watches import MAX_WATCHES

pytestmark = pytest.mark.anyio


async def _person(db: AsyncSession, org: Organization, role: str) -> User:
    user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=role))
    await db.flush()
    return user


async def _world(db: AsyncSession):
    owner = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(owner)
    await db.flush()
    org = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(org)
    await db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=owner.id, role="owner"))
    member = await _person(db, org, "member")
    agent = Agent(
        organization_id=org.id,
        name="Support",
        created_by_user_id=owner.id,
        slug=f"s-{uuid.uuid4().hex[:8]}",
        draft_spec={"name": "Support"},
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        agent_id=agent.id, organization_id=org.id, version=1, spec={"name": "Support"}
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    agent.status = "published"
    await db.flush()
    return org, owner, member, agent


def _ctx(org: Organization, user: User, role: OrgRoleName = OrgRoleName.OWNER) -> AuthContext:
    return AuthContext(user_id=user.id, organization_id=org.id, role=role.value)


def _trigger(org, agent, creator, **fields) -> AgentTrigger:
    defaults: dict[str, object] = {
        "organization_id": org.id,
        "agent_id": agent.id,
        "created_by_user_id": creator.id,
        "is_active": True,
        "schedule_kind": "interval",
        "interval_seconds": 3600,
        "prompt": "report",
        "next_fire_at": datetime.now(UTC) + timedelta(hours=1),
    }
    return AgentTrigger(**(defaults | fields))


async def _dependants(db, org, owner, member, agent) -> dict[str, object]:
    connection = McpConnection(
        scope="user",
        user_id=member.id,
        organization_id=org.id,
        name=f"c-{uuid.uuid4().hex[:6]}",
        url="https://mcp.example.com/sse",
        secret_key_version=1,
    )
    dataset = Dataset(organization_id=org.id, name=f"d-{uuid.uuid4().hex[:6]}")
    bot = ChannelBot(organization_id=org.id, platform="slack", name="Bot", token_encrypted="x")
    db.add_all([connection, dataset, bot])
    await db.flush()
    rows: dict[str, object] = {
        "mine": _trigger(org, agent, owner),
        "theirs": _trigger(org, agent, member, name="Member's report"),
        "paused": _trigger(org, agent, owner, is_active=False),
        "watch": Watch(
            organization_id=org.id,
            user_id=member.id,
            connection_id=connection.id,
            agent_id=agent.id,
            approved_sources=WatchSources(
                connection_id=connection.id, catalog_key="custom", endpoint_hash="0" * 64
            ).model_dump(mode="json"),
            title="Reviews",
            instructions="Waiting on me",
            exclusions=[],
            interval_minutes=60,
            next_run_at=datetime.now(UTC),
        ),
        "suite": EvalSuite(
            organization_id=org.id,
            agent_id=agent.id,
            dataset_id=dataset.id,
            owner_user_id=owner.id,
            name="nightly",
        ),
        "exposure": AgentExposure(
            organization_id=org.id, agent_id=agent.id, surface="slack", channel_bot_id=bot.id
        ),
        "embed": AgentEmbed(
            organization_id=org.id,
            agent_id=agent.id,
            name="Website",
            public_key=uuid.uuid4().hex,
            kind="widget",
            config={"kind": "widget"},
        ),
    }
    db.add_all(list(rows.values()))
    await db.flush()
    return rows


async def _grant_edit(db: AsyncSession, org: Organization, member: User, agent: Agent) -> None:
    db.add(
        ResourceGrant(
            organization_id=org.id,
            subject_user_id=member.id,
            resource_type="agent",
            resource_id=agent.id,
            level="edit",
        )
    )
    await db.flush()


async def _stops(db: AsyncSession, agent: Agent) -> set[tuple[str, uuid.UUID]]:
    rows = await db.scalars(select(AgentArchiveStop).where(AgentArchiveStop.agent_id == agent.id))
    return {(row.kind, row.item_id) for row in rows}


class TestArchiving:
    async def test_the_preview_lists_exactly_what_the_archive_turns_off(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        ctx = _ctx(org, owner)

        impact = await AgentArchiveService(db).impact(ctx, agent.id)
        await AgentRegistryService(db).archive(ctx, agent.id)

        listed = {(item.kind, item.id) for item in impact.items}
        assert impact.counts == {
            "routine": 2,
            "watch": 1,
            "eval_suite": 1,
            "exposure": 1,
            "embed": 1,
            "task": 0,
        }
        assert listed | {("watch", rows["watch"].id)} == await _stops(db, agent)  # type: ignore[attr-defined]
        assert impact.others_watches == 1
        assert ("routine", rows["paused"].id) not in listed  # type: ignore[attr-defined]
        for name in ("mine", "theirs", "watch", "suite", "exposure", "embed"):
            row = rows[name]
            await db.refresh(row)
            assert row.is_active is False, name  # type: ignore[attr-defined]
        assert rows["mine"].archived_at is not None  # type: ignore[attr-defined]
        assert rows["watch"].archived_at is not None  # type: ignore[attr-defined]
        assert rows["suite"].paused_reason == "agent_archived"  # type: ignore[attr-defined]
        await db.refresh(rows["paused"])
        assert rows["paused"].archived_at is None  # type: ignore[attr-defined]

    async def test_switching_off_a_binding_or_an_embed_is_audited_as_the_archiver(
        self, db: AsyncSession
    ):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)

        await AgentRegistryService(db).archive(_ctx(org, owner), agent.id)

        entries = {
            row.action: row
            for row in await db.scalars(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.action.in_(["agent.exposure_paused", "agent.embed_updated"])
                )
            )
        }
        paused, embed = entries["agent.exposure_paused"], entries["agent.embed_updated"]
        assert {paused.actor_user_id, embed.actor_user_id} == {owner.id}
        assert (paused.target_id, embed.target_id) == (str(agent.id), str(agent.id))
        assert paused.details == {
            "exposure_id": str(rows["exposure"].id),  # type: ignore[attr-defined]
            "changes": {"is_active": False},
            "reason": "agent_archived",
        }
        assert embed.details == {
            "embed_id": str(rows["embed"].id),  # type: ignore[attr-defined]
            "fields": ["is_active"],
            "reason": "agent_archived",
        }

    async def test_the_people_whose_routines_went_are_told_and_the_archiver_is_not(
        self, db: AsyncSession
    ):
        org, owner, member, agent = await _world(db)
        await _dependants(db, org, owner, member, agent)

        await AgentRegistryService(db).archive(_ctx(org, owner), agent.id)

        told = list(await db.scalars(select(Notification)))
        recipients = {row.recipient_user_id for row in told}
        assert recipients == {member.id}
        assert all(row.render_context["wording"] == "routine_moved_with_agent" for row in told)
        assert {row.event_type for row in told} == {"routine_moved_with_agent"}
        assert {row.render_context["routine_kind"] for row in told} == {"trigger", "watch"}

    async def test_a_refused_archive_turns_nothing_off(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        other, stranger, _, _ = await _world(db)

        with pytest.raises(NotFoundError):
            await AgentArchiveService(db).impact(_ctx(other, stranger), agent.id)
        with pytest.raises(NotFoundError):
            await AgentRegistryService(db).archive(_ctx(other, stranger), agent.id)

        await db.refresh(rows["mine"])
        assert rows["mine"].is_active is True  # type: ignore[attr-defined]
        assert await _stops(db, agent) == set()

    async def test_nothing_of_an_archived_agent_is_claimed(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        rows["mine"].next_fire_at = datetime.now(UTC) - timedelta(minutes=1)  # type: ignore[attr-defined]
        await db.flush()

        await AgentRegistryService(db).archive(_ctx(org, owner), agent.id)

        claimed = [
            row.id for row, _ in await agent_trigger_repo.claim_due(db, now=datetime.now(UTC))
        ]
        assert rows["mine"].id not in claimed  # type: ignore[attr-defined]


class TestRestoring:
    async def test_routines_and_watches_come_back_paused_and_the_rest_stays_off(
        self, db: AsyncSession
    ):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        ctx = _ctx(org, owner)
        registry = AgentRegistryService(db)
        await registry.archive(ctx, agent.id)

        await registry.unarchive(ctx, agent.id)

        for name in ("mine", "theirs", "watch"):
            await db.refresh(rows[name])
            assert rows[name].archived_at is None, name  # type: ignore[attr-defined]
            assert rows[name].is_active is False, name  # type: ignore[attr-defined]
        for name in ("suite", "exposure", "embed"):
            await db.refresh(rows[name])
            assert rows[name].is_active is False, name  # type: ignore[attr-defined]
        restored = [
            row
            for row in await db.scalars(select(Notification))
            if row.render_context.get("moved") == "restored"
        ]
        assert {row.recipient_user_id for row in restored} == {member.id}

    async def test_a_watch_whose_person_is_at_the_limit_stays_archived(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        ctx = _ctx(org, owner)
        registry = AgentRegistryService(db)
        await registry.archive(ctx, agent.id)
        watch = rows["watch"]
        others = [
            Watch(
                organization_id=org.id,
                user_id=member.id,
                connection_id=watch.connection_id,  # type: ignore[attr-defined]
                title=f"w{index}",
                instructions="x",
                exclusions=[],
                interval_minutes=60,
                next_run_at=datetime.now(UTC),
            )
            for index in range(MAX_WATCHES)
        ]
        db.add_all(others)
        await db.flush()

        await registry.unarchive(ctx, agent.id)
        stops = await AgentArchiveService(db).stops(_ctx(org, member), agent.id)

        await db.refresh(watch)
        assert watch.archived_at is not None  # type: ignore[attr-defined]
        listed = {item.id: item for item in stops.items}
        assert listed[watch.id].blocked == "owner_at_limit"  # type: ignore[attr-defined]
        assert listed[watch.id].can_enable is False  # type: ignore[attr-defined]

    async def test_a_watch_left_at_the_limit_turns_on_once_its_person_has_room(
        self, db: AsyncSession
    ):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        watch_id = rows["watch"].id  # type: ignore[attr-defined]
        registry = AgentRegistryService(db)
        await registry.archive(_ctx(org, owner), agent.id)
        others = [
            Watch(
                organization_id=org.id,
                user_id=member.id,
                connection_id=rows["watch"].connection_id,  # type: ignore[attr-defined]
                title=f"w{index}",
                instructions="x",
                exclusions=[],
                interval_minutes=60,
                next_run_at=datetime.now(UTC),
            )
            for index in range(MAX_WATCHES)
        ]
        db.add_all(others)
        await db.flush()
        await registry.unarchive(_ctx(org, owner), agent.id)
        others[0].is_active = False
        others[0].archived_at = datetime.now(UTC)
        await db.flush()
        service = AgentArchiveService(db)

        listed = {
            item.id: item for item in (await service.stops(_ctx(org, member), agent.id)).items
        }
        result = await service.enable(
            _ctx(org, member), agent.id, ArchiveStopEnable(ids=[watch_id])
        )

        assert listed[watch_id].can_enable is True
        assert [(item.id, item.enabled) for item in result.items] == [(watch_id, True)]
        watch = await db.get(Watch, watch_id)
        assert watch is not None
        await db.refresh(watch)
        assert watch.archived_at is None and watch.is_active is True


class TestTurningBackOn:
    async def test_each_item_is_turned_on_through_its_own_checks(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        # A refused item's savepoint expires the rows; their ids are read up front.
        ids = {name: row.id for name, row in rows.items()}  # type: ignore[attr-defined]
        ctx = _ctx(org, owner)
        registry = AgentRegistryService(db)
        service = AgentArchiveService(db)
        await registry.archive(ctx, agent.id)
        await registry.unarchive(ctx, agent.id)

        stops = await service.stops(ctx, agent.id)
        listed = {item.id: item for item in stops.items}
        assert ids["watch"] not in listed and stops.others_watches == 1
        assert listed[ids["mine"]].can_enable is True

        result = await service.enable(ctx, agent.id, ArchiveStopEnable())

        outcomes = {item.id: item for item in result.items}
        for name in ("suite", "exposure", "embed"):
            assert outcomes[ids[name]].enabled is True, name
        # A routine whose sources were never reviewed answers as its own Resume does.
        for name in ("mine", "theirs"):
            refused = outcomes[ids[name]]
            assert refused.enabled is False and refused.reason is not None
            assert "sources" in refused.reason
        assert ids["watch"] not in outcomes
        remaining = await service.stops(ctx, agent.id)
        assert {item.id for item in remaining.items} == {ids["mine"], ids["theirs"]}
        assert remaining.others_watches == 1

    async def test_a_selected_item_the_caller_may_not_turn_on_is_reported(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        rows["theirs"].runs_as_creator = True  # type: ignore[attr-defined]
        await db.flush()
        theirs_id, embed_id = rows["theirs"].id, rows["embed"].id  # type: ignore[attr-defined]
        ctx = _ctx(org, owner)
        registry = AgentRegistryService(db)
        await registry.archive(ctx, agent.id)
        await registry.unarchive(ctx, agent.id)

        result = await AgentArchiveService(db).enable(
            ctx, agent.id, ArchiveStopEnable(ids=[theirs_id, embed_id])
        )

        outcomes = {item.id: item for item in result.items}
        assert outcomes[theirs_id].enabled is False
        assert outcomes[theirs_id].reason == "creator_only"
        assert outcomes[embed_id].enabled is True

    async def test_turning_everything_on_passes_over_what_the_caller_may_not(
        self, db: AsyncSession
    ):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        rows["theirs"].runs_as_creator = True  # type: ignore[attr-defined]
        await db.flush()
        theirs_id, embed_id = rows["theirs"].id, rows["embed"].id  # type: ignore[attr-defined]
        ctx = _ctx(org, owner)
        registry = AgentRegistryService(db)
        await registry.archive(ctx, agent.id)
        await registry.unarchive(ctx, agent.id)
        records = await db.scalars(
            select(AgentArchiveStop).where(AgentArchiveStop.item_id == theirs_id)
        )
        assert "kind=routine" in repr(records.one())

        result = await AgentArchiveService(db).enable(ctx, agent.id, ArchiveStopEnable())

        outcomes = {item.id: item for item in result.items}
        assert theirs_id not in outcomes
        assert outcomes[embed_id].enabled is True
        remaining = await AgentArchiveService(db).stops(ctx, agent.id)
        assert theirs_id in {item.id for item in remaining.items}

    async def test_another_members_watch_is_counted_and_never_named(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        watch_id = rows["watch"].id  # type: ignore[attr-defined]
        service = AgentArchiveService(db)
        registry = AgentRegistryService(db)

        impact = await service.impact(_ctx(org, owner), agent.id)
        await registry.archive(_ctx(org, owner), agent.id)
        await registry.unarchive(_ctx(org, owner), agent.id)
        theirs = await service.stops(_ctx(org, owner), agent.id)
        selected = await service.enable(
            _ctx(org, owner), agent.id, ArchiveStopEnable(ids=[watch_id])
        )
        own = await service.stops(_ctx(org, member), agent.id)

        assert impact.counts["watch"] == 1 and impact.others_watches == 1
        assert "Reviews" not in impact.model_dump_json()
        assert theirs.others_watches == 1 and "Reviews" not in theirs.model_dump_json()
        assert selected.items == []
        assert own.others_watches == 0
        assert [(item.id, item.name) for item in own.items if item.kind == "watch"] == [
            (watch_id, "Reviews")
        ]

    async def test_a_key_without_personal_consent_counts_its_issuers_watch(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        await _dependants(db, org, owner, member, agent)
        key = replace(
            _ctx(org, member), api_key_id=uuid.uuid4(), key_scopes=frozenset({Perm.AGENTS_EDIT})
        )

        impact = await AgentArchiveService(db).impact(key, agent.id)

        assert impact.counts["watch"] == 1 and impact.others_watches == 1
        assert "Reviews" not in impact.model_dump_json()

    async def test_nothing_is_turned_on_while_the_agent_is_still_archived(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        await _dependants(db, org, owner, member, agent)
        ctx = _ctx(org, owner)
        await AgentRegistryService(db).archive(ctx, agent.id)

        with pytest.raises(BadRequestError):
            await AgentArchiveService(db).enable(ctx, agent.id, ArchiveStopEnable())

    async def test_another_organization_cannot_read_or_turn_on_anything(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        await _dependants(db, org, owner, member, agent)
        ctx = _ctx(org, owner)
        registry = AgentRegistryService(db)
        await registry.archive(ctx, agent.id)
        await registry.unarchive(ctx, agent.id)
        other, stranger, _, _ = await _world(db)

        with pytest.raises(NotFoundError):
            await AgentArchiveService(db).stops(_ctx(other, stranger), agent.id)
        with pytest.raises(NotFoundError):
            await AgentArchiveService(db).enable(
                _ctx(other, stranger), agent.id, ArchiveStopEnable()
            )

    async def test_an_item_turned_on_elsewhere_leaves_the_card(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        ctx = _ctx(org, owner)
        registry = AgentRegistryService(db)
        await registry.archive(ctx, agent.id)
        await registry.unarchive(ctx, agent.id)
        rows["embed"].is_active = True  # type: ignore[attr-defined]
        await db.flush()

        listed = {item.id for item in (await AgentArchiveService(db).stops(ctx, agent.id)).items}

        assert rows["embed"].id not in listed  # type: ignore[attr-defined]
        assert ("embed", rows["embed"].id) not in await _stops(db, agent)  # type: ignore[attr-defined]


class TestTheEdges:
    async def test_an_agent_with_nothing_running_is_archived_and_restored_quietly(
        self, db: AsyncSession
    ):
        org, owner, _, agent = await _world(db)
        ctx = _ctx(org, owner)

        impact = await AgentArchiveService(db).impact(ctx, agent.id)
        await AgentRegistryService(db).archive(ctx, agent.id)
        await AgentRegistryService(db).unarchive(ctx, agent.id)

        assert impact.items == [] and set(impact.counts.values()) == {0}
        assert (await AgentArchiveService(db).stops(ctx, agent.id)).total == 0

    async def test_what_somebody_restored_meanwhile_is_left_as_it_is(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        ctx = _ctx(org, owner)
        registry = AgentRegistryService(db)
        await registry.archive(ctx, agent.id)
        for name in ("mine", "watch"):
            rows[name].archived_at = None  # type: ignore[attr-defined]
        await db.flush()

        await registry.unarchive(ctx, agent.id)

        restored = [
            row
            for row in await db.scalars(select(Notification))
            if row.render_context.get("moved") == "restored"
        ]
        assert {row.render_context["routine_kind"] for row in restored} == {"trigger"}

    async def test_an_archive_by_hand_after_a_restore_survives_the_next_one(self, db: AsyncSession):
        from app.services.agent_trigger import AgentTriggerService
        from app.services.watches import WatchService

        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        routine_id, watch_id = rows["mine"].id, rows["watch"].id  # type: ignore[attr-defined]
        ctx = _ctx(org, owner)
        registry = AgentRegistryService(db)
        await registry.archive(ctx, agent.id)
        await registry.unarchive(ctx, agent.id)

        await AgentTriggerService(db).archive(ctx, agent.id, routine_id)
        await WatchService(db).archive(_ctx(org, member), watch_id)
        await registry.archive(ctx, agent.id)
        await registry.unarchive(ctx, agent.id)

        routine = await db.get(AgentTrigger, routine_id)
        watch = await db.get(Watch, watch_id)
        assert routine is not None and watch is not None
        await db.refresh(routine)
        await db.refresh(watch)
        assert routine.archived_at is not None
        assert watch.archived_at is not None

    async def test_a_person_turns_their_own_watch_back_on(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        rows = await _dependants(db, org, owner, member, agent)
        watch_id = rows["watch"].id  # type: ignore[attr-defined]
        registry = AgentRegistryService(db)
        await registry.archive(_ctx(org, owner), agent.id)
        await registry.unarchive(_ctx(org, owner), agent.id)
        await _grant_edit(db, org, member, agent)

        result = await AgentArchiveService(db).enable(
            _ctx(org, member, OrgRoleName.MEMBER), agent.id, ArchiveStopEnable(ids=[watch_id])
        )

        assert [(item.id, item.enabled) for item in result.items] == [(watch_id, True)]


async def test_an_agents_records_go_with_it(db: AsyncSession):
    org, owner, member, agent = await _world(db)
    await _dependants(db, org, owner, member, agent)
    await AgentRegistryService(db).archive(_ctx(org, owner), agent.id)
    agent_id = agent.id

    await db.delete(agent)
    await db.flush()

    rows = await db.scalars(select(AgentArchiveStop).where(AgentArchiveStop.agent_id == agent_id))
    assert list(rows) == []


class TestNothingNewRunsForAnArchivedAgent:
    @pytest.mark.parametrize("kind", ["routine", "exposure", "embed", "eval_suite"])
    async def test_creating_one_is_refused(self, db: AsyncSession, kind: str):
        from app.schemas.agent_embed import EmbedCreate
        from app.schemas.agent_exposure import ExposureCreate
        from app.schemas.agent_trigger import TriggerCreate
        from app.schemas.eval_suite import EvalSuiteCreate
        from app.services.agent_embed import AgentEmbedService
        from app.services.agent_exposure import AgentExposureService
        from app.services.agent_trigger import AgentTriggerService
        from app.services.eval_suite import EvalSuiteService

        org, owner, _, agent = await _world(db)
        ctx = _ctx(org, owner)
        bot = ChannelBot(organization_id=org.id, platform="slack", name="Bot", token_encrypted="x")
        dataset = Dataset(organization_id=org.id, name=f"d-{uuid.uuid4().hex[:6]}")
        db.add_all([bot, dataset])
        await db.flush()
        await AgentRegistryService(db).archive(ctx, agent.id)

        with pytest.raises(BadRequestError) as refused:
            if kind == "routine":
                await AgentTriggerService(db).create(
                    ctx, agent.id, TriggerCreate(prompt="report", interval_seconds=3600)
                )
            elif kind == "exposure":
                await AgentExposureService(db).create(
                    ctx, agent.id, ExposureCreate(channel_bot_id=bot.id)
                )
            elif kind == "embed":
                await AgentEmbedService(db).create(
                    ctx,
                    EmbedCreate(agent_id=agent.id, name="Site", config={"kind": "widget"}),
                )
            else:
                await EvalSuiteService(db).create(
                    ctx, agent.id, EvalSuiteCreate(name="nightly", dataset_id=dataset.id)
                )

        assert refused.value.message == "This agent is archived. Restore it first"


async def _planned_task(db: AsyncSession, org: Organization, owner: User, agent: Agent, title: str):
    from app.schemas.task import TaskCreate
    from app.services.tasks import TaskService

    return await TaskService(db).create(
        _ctx(org, owner),
        TaskCreate(
            scope="private",
            title=title,
            assignee_agent_id=agent.id,
            start_at=datetime.now(UTC) + timedelta(hours=1),
        ),
    )


async def _task_trigger(db: AsyncSession, task_id: uuid.UUID) -> AgentTrigger:
    from app.db.models.task_board import TaskLink

    link = await db.get(TaskLink, task_id)
    assert link is not None and link.trigger_id is not None
    trigger = await db.get(AgentTrigger, link.trigger_id)
    assert trigger is not None
    return trigger


class TestPlannedTasks:
    async def test_the_archive_cancels_planned_tasks_and_a_restore_leaves_them_cancelled(
        self, db: AsyncSession
    ):
        from app.db.models.task_board import TaskLink
        from app.services.task_execution import TaskExecution
        from app.services.tasks import TaskService

        org, owner, _, agent = await _world(db)
        ctx = _ctx(org, owner)
        planned = await _planned_task(db, org, owner, agent, "Prepare reply")
        trigger = await _task_trigger(db, planned.id)
        working = await _planned_task(db, org, owner, agent, "Already running")
        assert await TaskExecution(db).started(ctx, await _task_trigger(db, working.id))
        detached = await _planned_task(db, org, owner, agent, "Detached")
        link = await db.get(TaskLink, detached.id)
        assert link is not None
        link.trigger_id = None
        await db.flush()
        registry = AgentRegistryService(db)
        archive = AgentArchiveService(db)

        impact = await archive.impact(ctx, agent.id)
        await registry.archive(ctx, agent.id)
        await registry.unarchive(ctx, agent.id)
        stops = await archive.stops(ctx, agent.id)
        enabled = await archive.enable(ctx, agent.id, ArchiveStopEnable())

        assert impact.counts["task"] == 1
        assert [(item.kind, item.id, item.name, item.table_id) for item in impact.items] == [
            ("task", planned.id, "Prepare reply", planned.table_id)
        ]
        tasks = TaskService(db)
        assert (await tasks.get(ctx, planned.id)).status == "cancelled"
        assert (await tasks.get(ctx, working.id)).status == "in_progress"
        await db.refresh(trigger)
        assert trigger.is_active is False and trigger.archived_at is None
        assert await _stops(db, agent) == {("task", planned.id)}
        assert [
            (item.kind, item.id, item.table_id, item.can_enable, item.blocked)
            for item in stops.items
        ] == [("task", planned.id, planned.table_id, False, "task_cancelled")]
        assert enabled.items == []
        assert (await tasks.get(ctx, planned.id)).status == "cancelled"

    async def test_a_cancelled_task_scheduled_again_or_gone_leaves_the_card(self, db: AsyncSession):
        from app.schemas.task import TaskFields, TaskUpdate
        from app.services.tasks import TaskService

        org, owner, _, agent = await _world(db)
        ctx = _ctx(org, owner)
        task = await _planned_task(db, org, owner, agent, "Prepare reply")
        registry = AgentRegistryService(db)
        await registry.archive(ctx, agent.id)
        await registry.unarchive(ctx, agent.id)
        db.add(
            AgentArchiveStop(
                organization_id=org.id, agent_id=agent.id, kind="task", item_id=uuid.uuid4()
            )
        )
        await db.flush()
        tasks = TaskService(db)
        current = await tasks.get(ctx, task.id)

        await tasks.update(
            ctx,
            task.id,
            TaskUpdate(
                **current.model_dump(include=set(TaskFields.model_fields)) | {"status": "planned"},
                expected_revision=current.revision,
            ),
        )

        assert (await AgentArchiveService(db).stops(ctx, agent.id)).items == []
        assert await _stops(db, agent) == set()

    @pytest.mark.parametrize("archived", [True, False])
    async def test_a_refused_task_run_is_cancelled_only_when_its_agent_is_archived(
        self, db: AsyncSession, archived: bool
    ):
        """A task left planned by an archive that predates the cascade settles on its next fire."""
        from app.services.task_execution import TaskExecution
        from app.services.tasks import TaskService

        org, owner, _, agent = await _world(db)
        task = await _planned_task(db, org, owner, agent, "Prepare reply")
        trigger = await _task_trigger(db, task.id)
        if archived:
            agent.status = "archived"
            await db.flush()

        await TaskExecution(db).unavailable(trigger)

        status = (await TaskService(db).get(_ctx(org, owner), task.id)).status
        assert status == ("cancelled" if archived else "blocked")

    async def test_a_task_on_a_board_the_archiver_cannot_see_is_cancelled_but_never_named(
        self, db: AsyncSession
    ):
        from app.services.tasks import TaskService

        org, owner, member, agent = await _world(db)
        await _grant_edit(db, org, member, agent)
        task = await _planned_task(db, org, owner, agent, "Owner's private plan")
        archiver = _ctx(org, member, OrgRoleName.MEMBER)
        registry = AgentRegistryService(db)
        archive = AgentArchiveService(db)

        impact = await archive.impact(archiver, agent.id)
        await registry.archive(archiver, agent.id)
        await registry.unarchive(archiver, agent.id)
        stops = await archive.stops(archiver, agent.id)
        owners = await archive.stops(_ctx(org, owner), agent.id)

        assert impact.counts["task"] == 1 and impact.hidden_tasks == 1
        assert [item for item in impact.items if item.kind == "task"] == []
        assert (stops.items, stops.hidden_tasks) == ([], 1)
        assert [(item.id, owners.hidden_tasks) for item in owners.items] == [(task.id, 0)]
        assert (await TaskService(db).get(_ctx(org, owner), task.id)).status == "cancelled"

    async def test_a_task_on_an_archived_board_is_settled_when_the_board_comes_back(
        self, db: AsyncSession
    ):
        from app.services.agent_trigger import AgentTriggerService
        from app.services.tasks import TaskService
        from app.services.virtual_tables import VirtualTableService

        org, owner, _, agent = await _world(db)
        ctx = _ctx(org, owner)
        refused = await _planned_task(db, org, owner, agent, "Refused while archived")
        waiting = await _planned_task(db, org, owner, agent, "Not yet due")
        trigger = await _task_trigger(db, refused.id)
        tables = VirtualTableService(db)
        await tables.archive_table(ctx, refused.table_id)
        registry = AgentRegistryService(db)

        impact = await AgentArchiveService(db).impact(ctx, agent.id)
        await registry.archive(ctx, agent.id)
        await AgentTriggerService(db)._disable(trigger, reason="agent_not_runnable")
        await tables.unarchive_table(ctx, refused.table_id)

        assert impact.counts["task"] == 0
        assert await _stops(db, agent) == set()
        tasks = TaskService(db)
        assert (await tasks.get(ctx, refused.id)).status == "cancelled"
        assert (await tasks.get(ctx, waiting.id)).status == "planned"
        assert (await _task_trigger(db, waiting.id)).is_active

    async def test_a_task_a_concurrent_edit_holds_is_left_to_its_refused_run(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ):
        from app.repositories import task as task_repo
        from app.services.tasks import TaskService

        org, owner, _, agent = await _world(db)
        ctx = _ctx(org, owner)
        task = await _planned_task(db, org, owner, agent, "Being rescheduled")
        trigger = await _task_trigger(db, task.id)
        read = task_repo.record

        async def held(*args, skip_locked: bool = False, **kwargs):
            return None if skip_locked else await read(*args, **kwargs)

        monkeypatch.setattr(task_repo, "record", held)

        await AgentRegistryService(db).archive(ctx, agent.id)

        monkeypatch.setattr(task_repo, "record", read)
        assert (await TaskService(db).get(ctx, task.id)).status == "planned"
        assert trigger.is_active and await _stops(db, agent) == set()


async def _delegating(
    db: AsyncSession, org: Organization, owner: User, delegate: Agent, name: str, **fields: object
) -> Agent:
    pin = {"agent_id": str(delegate.id), "agent_version_id": str(delegate.current_version_id)}
    spec = {"name": name, "subagents": [pin]}
    caller = Agent(
        organization_id=org.id,
        name=name,
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        slug=f"d-{uuid.uuid4().hex[:8]}",
        draft_spec=spec,
        **fields,
    )
    db.add(caller)
    await db.flush()
    version = AgentVersion(agent_id=caller.id, organization_id=org.id, version=1, spec=spec)
    db.add(version)
    await db.flush()
    caller.current_version_id = version.id
    await db.flush()
    return caller


def _environment(org: Organization, agent: Agent, version_id: uuid.UUID | None) -> AgentEnvironment:
    assert version_id is not None
    return AgentEnvironment(
        organization_id=org.id, agent_id=agent.id, name="production", version_id=version_id
    )


class TestDelegatingAgents:
    async def test_the_preview_names_the_live_agents_that_delegate_to_it(self, db: AsyncSession):
        org, owner, _member, agent = await _world(db)
        lead = await _delegating(db, org, owner, agent, "Lead", status="published")
        await _delegating(db, org, owner, agent, "Retired", status="archived")

        impact = await AgentArchiveService(db).impact(_ctx(org, owner), agent.id)

        assert [(item.id, item.name) for item in impact.delegators] == [(lead.id, "Lead")]
        assert impact.hidden_delegators == 0

    async def test_an_environment_still_pinned_to_a_delegating_version_names_its_agent(
        self, db: AsyncSession
    ):
        org, owner, _member, agent = await _world(db)
        both = await _delegating(db, org, owner, agent, "Both", status="published")
        db.add(_environment(org, both, both.current_version_id))
        moved_on = await _delegating(db, org, owner, agent, "Moved on", status="published")
        delegating_version = moved_on.current_version_id
        newer = AgentVersion(
            agent_id=moved_on.id, organization_id=org.id, version=2, spec={"name": "Moved on"}
        )
        db.add(newer)
        await db.flush()
        moved_on.current_version_id = newer.id
        db.add(_environment(org, moved_on, delegating_version))
        await db.flush()

        impact = await AgentArchiveService(db).impact(_ctx(org, owner), agent.id)

        assert [item.name for item in impact.delegators] == ["Both", "Moved on"]

    async def test_a_delegating_agent_the_reader_may_not_configure_is_only_counted(
        self, db: AsyncSession
    ):
        org, owner, member, agent = await _world(db)
        await _grant_edit(db, org, member, agent)
        await _delegating(db, org, owner, agent, "Private lead", visibility="private")

        impact = await AgentArchiveService(db).impact(
            _ctx(org, member, OrgRoleName.MEMBER), agent.id
        )

        assert impact.delegators == [] and impact.hidden_delegators == 1
        assert "Private lead" not in impact.model_dump_json()

    async def test_a_key_that_may_only_edit_counts_the_delegating_agents(self, db: AsyncSession):
        org, owner, member, agent = await _world(db)
        await _delegating(db, org, owner, agent, "Lead", status="published")
        key = replace(
            _ctx(org, member), api_key_id=uuid.uuid4(), key_scopes=frozenset({Perm.AGENTS_EDIT})
        )

        impact = await AgentArchiveService(db).impact(key, agent.id)

        assert impact.delegators == [] and impact.hidden_delegators == 1
