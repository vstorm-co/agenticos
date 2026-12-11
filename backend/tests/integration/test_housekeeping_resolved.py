"""A change made outside the Review menu that settles a suggestion leaves one History entry.

What a mock cannot show: that the entry names who made the change and what it changed,
from the value before to the value after, for every path that judges a resource again;
that a change History already counts (a pause, an archive) is not listed twice; and that
a member reads only the entries they made.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.permissions import AuthContext
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.audit_log import AppAdminAuditLog
from app.schemas.agent_trigger import TriggerUpdate
from app.schemas.housekeeping import HousekeepingChange, HousekeepingHistoryItem
from app.schemas.sync_source import SyncSourceUpdate
from app.schemas.watch import WatchUpdate
from app.services.agent_registry import AgentRegistryService
from app.services.agent_trigger import AgentTriggerService
from app.services.housekeeping import HousekeepingService
from app.services.sync_source import SyncSourceService
from app.services.watches import WatchService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago
from tests.integration.test_housekeeping_archive import _flagged, _gone, _pass
from tests.integration.test_housekeeping_auto_pause import _unread
from tests.integration.test_housekeeping_knowledge import TestCadence as _SyncCadence
from tests.integration.test_housekeeping_models import COSTLY, _finding, _profile, _runs
from tests.integration.test_housekeeping_personal_mcp import _own, _tracking
from tests.integration.test_housekeeping_routines import _paused_since
from tests.integration.test_housekeeping_skills import _skill

pytestmark = pytest.mark.anyio

RESOLVED = "housekeeping.finding_resolved"


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    tenant = await Tenant(db).setup()
    await _tracking(db, days_ago=1000)
    return tenant


async def _history(tenant: Tenant, caller: AuthContext, *, own: bool = False):
    return (await HousekeepingService(tenant.db).history(caller, own=own)).items


async def _resolved(tenant: Tenant, caller: AuthContext) -> list[HousekeepingHistoryItem]:
    return [item for item in await _history(tenant, caller) if item.kind == "resolved"]


async def _entries(db: AsyncSession) -> list[AppAdminAuditLog]:
    return list(
        await db.scalars(select(AppAdminAuditLog).where(AppAdminAuditLog.action == RESOLVED))
    )


async def test_publishing_a_cheaper_model_records_the_switch_from_one_to_the_other(
    db: AsyncSession, tenant: Tenant
) -> None:
    costly = await _profile(tenant, output="15", input_price="3")
    step = await _profile(tenant, output="4", input_price="1")
    await _profile(tenant, output="2", input_price="0.5")
    registry = AgentRegistryService(db)
    agent = await registry.create(
        tenant.owner,
        AgentSpec(name="Contract Reviewer", instructions="Review.", model_profile_id=costly.id),
    )
    first = await registry.publish(tenant.owner, agent.id)
    first.created_at = _days_ago(90)
    await db.flush()
    await _runs(tenant, agent, costly, 12)
    await HousekeepingService(db).compute(tenant.org.id, now=NOW)
    finding = await _finding(db, agent.id, COSTLY)
    assert finding is not None

    draft = AgentSpec.model_validate(agent.draft_spec)
    draft.model_profile_id = step.id
    agent.draft_spec = draft.model_dump(mode="json")
    await db.flush()
    await registry.publish(tenant.owner, agent.id)

    [item] = await _resolved(tenant, tenant.owner)
    assert (item.actor_user_id, item.resource_type, item.resource_id) == (
        tenant.owner.user_id,
        "agent",
        agent.id,
    )
    assert item.resource_name == "Contract Reviewer"
    assert (item.change, item.before, item.after) == ("model", costly.label, step.label)
    assert item.reason == finding.reason_key
    assert item.params["runs"] == finding.params["runs"]
    [row] = await _entries(db)
    assert row.details is not None and row.details["finding_id"] == str(finding.id)
    assert row.details["rule"] == COSTLY


async def test_publishing_without_an_archived_binding_records_the_publish(
    db: AsyncSession, tenant: Tenant
) -> None:
    profile = await _profile(tenant, output="2", input_price="0.5")
    skill = await _skill(db, tenant, archived_days=3)
    registry = AgentRegistryService(db)
    agent = await registry.create(
        tenant.owner, AgentSpec(name="Support", instructions="Help.", model_profile_id=profile.id)
    )
    await registry.publish(tenant.owner, agent.id)
    agent.draft_spec = agent.draft_spec | {"skill_ids": [str(skill.id)]}
    await db.flush()
    await HousekeepingService(db).compute(tenant.org.id, now=NOW)
    assert agent.id in await _flagged(tenant, "agent", "agent_archived_bindings")

    agent.draft_spec = agent.draft_spec | {"skill_ids": []}
    await db.flush()
    await registry.publish(tenant.owner, agent.id)

    await _gone(tenant, "agent", "agent_archived_bindings", agent.id)
    [item] = await _resolved(tenant, tenant.owner)
    assert (item.change, item.before, item.after) == ("published", None, None)
    assert item.reason == "archived_bindings"


async def test_a_sync_run_less_often_records_the_schedule_before_and_after(
    db: AsyncSession, tenant: Tenant
) -> None:
    base, source = await _SyncCadence()._setup(tenant, syncs=20, search_days=(1, 8, 15, 22))
    await HousekeepingService(db).compute(tenant.org.id, now=datetime.now(UTC))
    assert base.id in await _flagged(tenant, "knowledge_base", "kb_sync_cadence")

    await SyncSourceService(db).update_source(
        str(source.id), SyncSourceUpdate(schedule_minutes=10080), ctx=tenant.owner
    )

    assert base.id not in await _flagged(tenant, "knowledge_base", "kb_sync_cadence")
    [item] = await _resolved(tenant, tenant.owner)
    assert (item.resource_type, item.resource_id, item.resource_name) == (
        "knowledge_base",
        base.id,
        base.name,
    )
    assert (item.change, item.before, item.after) == ("sync_schedule", 60, 10080)
    assert item.reason == "synced_more_than_searched"


async def test_a_routine_resumed_records_the_resume(db: AsyncSession, tenant: Tenant) -> None:
    routine = await tenant.routine(await tenant.agent(published=True))
    await _paused_since(db, AgentTrigger, routine.id, 45)
    await _pass(tenant)
    assert routine.id in await _flagged(tenant, "routine", "routine_paused")
    routine.is_active = True
    await db.flush()

    closed = await HousekeepingService(db).reconsider(
        tenant.org.id,
        resource_type="routine",
        resource_id=routine.id,
        actor_user_id=tenant.owner.user_id,
        change=HousekeepingChange(what="resumed"),
    )

    assert closed == 1
    [item] = await _resolved(tenant, tenant.owner)
    assert (item.resource_type, item.resource_id, item.change) == ("routine", routine.id, "resumed")
    assert (item.before, item.after, item.days) == (None, None, 45)


async def test_a_routine_paused_by_hand_is_listed_once_as_its_pause(
    db: AsyncSession, tenant: Tenant
) -> None:
    routine = await _unread(tenant)
    await _pass(tenant)
    assert routine.id in await _flagged(tenant, "routine", "routine_unread")

    await AgentTriggerService(db).update(
        tenant.owner, routine.agent_id, routine.id, TriggerUpdate(is_active=False)
    )

    await _gone(tenant, "routine", "routine_unread", routine.id)
    assert await _entries(db) == []
    assert [item.kind for item in await _history(tenant, tenant.owner)] == ["paused"]


async def test_an_archive_is_listed_once_as_the_archive(db: AsyncSession, tenant: Tenant) -> None:
    routine = await _unread(tenant)
    await _pass(tenant)

    await AgentTriggerService(db).archive(tenant.owner, routine.agent_id, routine.id)

    await _gone(tenant, "routine", "routine_unread", routine.id)
    assert await _entries(db) == []
    assert [item.kind for item in await _history(tenant, tenant.owner)] == ["archived"]


async def test_a_watch_paused_by_hand_records_the_pause(db: AsyncSession, tenant: Tenant) -> None:
    own = await _own(db, tenant.owner, created_days=1)
    watch = await tenant.watch(
        tenant.owner, connection_id=own.id, is_active=True, created_at=_days_ago(90)
    )
    await _pass(tenant)

    await WatchService(db).update(tenant.owner, watch.id, WatchUpdate(is_active=False))

    [item] = await _resolved(tenant, tenant.owner)
    assert (item.resource_type, item.resource_id, item.change) == ("watch", watch.id, "paused")
    assert item.actor_user_id == tenant.owner.user_id


async def test_a_member_reads_only_the_changes_they_made(db: AsyncSession, tenant: Tenant) -> None:
    member = await tenant.person("member")
    other = await tenant.person("member")
    own = await _own(db, member, created_days=1)
    watch = await tenant.watch(
        member, connection_id=own.id, is_active=True, created_at=_days_ago(90)
    )
    await _pass(tenant)

    await WatchService(db).update(member, watch.id, WatchUpdate(is_active=False))

    [theirs] = await _resolved(tenant, member)
    assert (theirs.actor_user_id, theirs.resource_id) == (member.user_id, watch.id)
    assert await _resolved(tenant, other) == []
    assert [item.resource_id for item in await _resolved(tenant, tenant.owner)] == [watch.id]
    assert [
        item for item in await _history(tenant, tenant.owner, own=True) if item.kind == "resolved"
    ] == []


async def test_another_organization_never_reads_the_entry(db: AsyncSession, tenant: Tenant) -> None:
    own = await _own(db, tenant.owner, created_days=1)
    watch = await tenant.watch(
        tenant.owner, connection_id=own.id, is_active=True, created_at=_days_ago(90)
    )
    await _pass(tenant)
    await WatchService(db).update(tenant.owner, watch.id, WatchUpdate(is_active=False))
    elsewhere = await Tenant(db).setup()

    assert await _resolved(elsewhere, elsewhere.owner) == []
