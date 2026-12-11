"""What History used to miss: deletions, restores, an archive's cascade and the master switch."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.db.models.audit_log import AppAdminAuditLog
from app.schemas.housekeeping import (
    HousekeepingHistoryItem,
    HousekeepingSettingChange,
    HousekeepingSettingsUpdate,
)
from app.services.housekeeping import HousekeepingService
from app.services.knowledge_base import KnowledgeBaseService
from app.services.sync_source import SyncSourceService
from app.services.watches import WatchService
from tests.integration.test_housekeeping import Tenant, _days_ago
from tests.integration.test_housekeeping_history import _audit, _suggest
from tests.integration.test_housekeeping_knowledge import _base, _source
from tests.integration.test_housekeeping_personal_mcp import _own, _tracking

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    tenant = await Tenant(db).setup()
    await _tracking(db, days_ago=1000)
    return tenant


async def _history(tenant: Tenant, caller: AuthContext) -> list[HousekeepingHistoryItem]:
    return (await HousekeepingService(tenant.db).history(caller)).items


async def _actions(db: AsyncSession, action: str) -> list[AppAdminAuditLog]:
    return list(await db.scalars(select(AppAdminAuditLog).where(AppAdminAuditLog.action == action)))


class TestDeletes:
    async def test_deleting_a_flagged_knowledge_base_is_audited_and_listed_by_name(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        name = base.name
        await _suggest(tenant, "knowledge_base", base.id, rule="knowledge_unsearched")

        await KnowledgeBaseService(db).delete(base.id, ctx=tenant.owner)

        [row] = await _actions(db, "knowledge_base.deleted")
        assert (row.actor_user_id, row.target_id) == (tenant.owner.user_id, str(base.id))
        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.resource_type, item.resource_id, item.resource_name) == (
            "deleted",
            "knowledge_base",
            base.id,
            name,
        )
        assert item.reason == "knowledge_unsearched"

    async def test_deleting_a_flagged_watch_is_audited_and_listed_by_name(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        own = await _own(db, tenant.owner, created_days=1)
        watch = await tenant.watch(tenant.owner, connection_id=own.id, created_at=_days_ago(90))
        title = watch.title
        await _suggest(tenant, "watch", watch.id, rule="routine_paused")

        await WatchService(db).delete(tenant.owner, watch.id)

        [row] = await _actions(db, "watch.deleted")
        assert row.details == {"name": title}
        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.resource_type, item.resource_name) == ("deleted", "watch", title)

    async def test_deleting_a_flagged_base_s_sync_source_is_a_change_to_the_base(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        source = await _source(tenant, base)
        await _suggest(tenant, "knowledge_base", base.id, rule="kb_sync_cadence")

        await SyncSourceService(db).delete_source(str(source.id), ctx=tenant.owner)

        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.resource_type, item.resource_id, item.resource_name) == (
            "changed",
            "knowledge_base",
            base.id,
            base.name,
        )

    async def test_deleting_one_with_nothing_suggested_is_audited_but_not_listed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)

        await KnowledgeBaseService(db).delete(base.id, ctx=tenant.owner)

        assert len(await _actions(db, "knowledge_base.deleted")) == 1
        assert await _history(tenant, tenant.owner) == []


class TestSettingsChanges:
    async def test_each_moved_value_is_listed_before_and_after_master_switch_first(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await HousekeepingService(db).update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {
                    "enabled": False,
                    "routine_unread": {"days": 14},
                    "auto_pause": {"enabled": True},
                    "key_auto_revoke_policy": {"enabled": True, "days": 90},
                    "skill": {"days": 45, "enabled": True},
                }
            ),
        )

        [item] = await _history(tenant, tenant.owner)
        assert item.kind == "settings_updated"
        assert item.settings == [
            HousekeepingSettingChange(setting="enabled", value="enabled", before=True, after=False),
            HousekeepingSettingChange(setting="routine_unread", value="days", before=30, after=14),
            HousekeepingSettingChange(setting="skill", value="days", before=60, after=45),
            HousekeepingSettingChange(
                setting="key_auto_revoke_policy", value="enabled", before=False, after=True
            ),
            HousekeepingSettingChange(
                setting="auto_pause", value="enabled", before=False, after=True
            ),
        ]

    async def test_a_value_set_to_what_it_already_was_moves_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await HousekeepingService(db).update_settings(
            tenant.owner, HousekeepingSettingsUpdate.model_validate({"agent": {"days": 60}})
        )

        [item] = await _history(tenant, tenant.owner)
        assert (item.fields, item.settings) == (["agent"], [])

    async def test_an_entry_recorded_before_values_were_lists_none(self, tenant: Tenant) -> None:
        await _audit(
            tenant,
            "housekeeping.settings_updated",
            actor=tenant.owner,
            target_type="organization",
            target_id=tenant.org.id,
            details={"fields": ["agent"]},
        )

        [item] = await _history(tenant, tenant.owner)
        assert (item.fields, item.settings) == (["agent"], [])


class TestAnArchivesCascade:
    async def test_an_archived_agent_says_how_many_of_each_kind_went_with_it(
        self, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        quiet = await tenant.agent()
        await _suggest(tenant, "agent", agent.id)
        await _suggest(tenant, "agent", quiet.id)
        stopped = {"routine": 3, "watch": 1, "eval_suite": 2, "exposure": 1}
        for archived, details in ((agent, {"stopped": stopped}), (quiet, None)):
            await _audit(
                tenant,
                "agent.archived",
                actor=tenant.owner,
                target_type="agent",
                target_id=archived.id,
                details=details,
            )

        listed = {item.resource_id: item.stopped for item in await _history(tenant, tenant.owner)}
        assert listed == {agent.id: stopped, quiet.id: {}}

    async def test_only_an_agent_s_archive_carries_the_count(self, tenant: Tenant) -> None:
        base = await _base(tenant)
        await _suggest(tenant, "knowledge_base", base.id)
        await _audit(
            tenant,
            "knowledge_base.archived",
            actor=tenant.owner,
            target_type="knowledge_base",
            target_id=base.id,
            details={"name": base.name, "stopped": {"routine": 1}},
        )

        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.stopped) == ("archived", {})
