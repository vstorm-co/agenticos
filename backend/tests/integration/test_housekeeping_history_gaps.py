"""What History used to miss: deletions, restores, an archive's cascade and the master switch."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.core.audit as audit_module
from app.core.audit import set_api_key
from app.core.permissions import AuthContext
from app.db.models.agent import AgentStatus
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.housekeeping import (
    HousekeepingFinding,
    HousekeepingKeep,
    HousekeepingPlannedAction,
)
from app.db.models.notification import Notification
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.repositories import api_key as api_key_repo
from app.repositories import housekeeping_repo, member_repo
from app.schemas.housekeeping import (
    HousekeepingHistoryItem,
    HousekeepingKeepCreate,
    HousekeepingSettingChange,
    HousekeepingSettingsUpdate,
    HousekeepingVia,
)
from app.schemas.sync_source import SyncSourceUpdate
from app.services.agent_registry import AgentRegistryService
from app.services.agent_trigger import AgentTriggerService
from app.services.channel_bot import ChannelBotService
from app.services.housekeeping import ApiKeyRevocationPolicy, HousekeepingService
from app.services.knowledge_base import KnowledgeBaseService
from app.services.member import MemberService, end_membership
from app.services.sync_source import SyncSourceService
from app.services.watches import WatchService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago
from tests.integration.test_housekeeping_access import _key, _policy
from tests.integration.test_housekeeping_auto_pause import _actions as _planned_actions
from tests.integration.test_housekeeping_auto_pause import _pass, _switch, _unread
from tests.integration.test_housekeeping_channels import _bot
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
        assert row.details is not None
        assert row.details["name"] == title
        assert row.details["housekeeping"]["rule"] == "routine_paused"
        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.resource_type, item.resource_name) == ("deleted", "watch", title)

    async def test_deleting_a_flagged_base_s_sync_source_is_listed_once_as_what_settled_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        source = await _source(tenant, base)
        await _suggest(tenant, "knowledge_base", base.id, rule="kb_sync_cadence")

        await SyncSourceService(db).delete_source(str(source.id), ctx=tenant.owner)

        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.resource_type, item.resource_id, item.resource_name) == (
            "resolved",
            "knowledge_base",
            base.id,
            base.name,
        )
        assert (item.change, item.before) == ("source_removed", source.name)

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
        await _audit(
            tenant,
            "agent.archived",
            actor=tenant.owner,
            target_type="agent",
            target_id=agent.id,
            details={"stopped": stopped},
        )
        await _audit(
            tenant, "agent.archived", actor=tenant.owner, target_type="agent", target_id=quiet.id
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


async def _archived_then_restored(tenant: Tenant, agent_id: uuid.UUID) -> None:
    for action in ("agent.archived", "agent.unarchived"):
        await _audit(tenant, action, actor=tenant.owner, target_type="agent", target_id=agent_id)


class TestRestores:
    async def test_restoring_what_a_counted_archive_took_is_listed_after_it(
        self, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        await _suggest(tenant, "agent", agent.id)
        await _archived_then_restored(tenant, agent.id)

        kinds = [(item.kind, item.resource_id) for item in await _history(tenant, tenant.owner)]
        assert kinds == [("restored", agent.id), ("archived", agent.id)]

    async def test_a_restore_with_nothing_counted_before_it_is_not_listed(
        self, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        await _archived_then_restored(tenant, agent.id)

        assert await _history(tenant, tenant.owner) == []

    async def test_another_resource_s_archive_does_not_count_a_restore(
        self, tenant: Tenant
    ) -> None:
        archived, restored = await tenant.agent(), await tenant.agent()
        await _suggest(tenant, "agent", archived.id)
        await _audit(
            tenant, "agent.archived", actor=tenant.owner, target_type="agent", target_id=archived.id
        )
        await _audit(
            tenant,
            "agent.unarchived",
            actor=tenant.owner,
            target_type="agent",
            target_id=restored.id,
        )

        assert [item.kind for item in await _history(tenant, tenant.owner)] == ["archived"]

    async def test_another_organization_s_archive_does_not_count_a_restore(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        other = await Tenant(db).setup()
        await _suggest(other, "agent", agent.id)
        await _audit(
            other, "agent.archived", actor=other.owner, target_type="agent", target_id=agent.id
        )
        await _audit(
            tenant, "agent.unarchived", actor=tenant.owner, target_type="agent", target_id=agent.id
        )

        assert await _history(tenant, tenant.owner) == []

    async def test_resuming_a_routine_housekeeping_paused_is_listed(self, tenant: Tenant) -> None:
        routine = await tenant.routine(await tenant.agent())
        await _audit(
            tenant,
            "housekeeping.policy_paused",
            actor=None,
            target_type="routine",
            target_id=routine.id,
        )
        await _audit(
            tenant,
            "agent.trigger_resumed",
            actor=tenant.owner,
            target_type="agent",
            target_id=routine.agent_id,
            details={"trigger_id": str(routine.id)},
        )

        kinds = [(item.kind, item.resource_id) for item in await _history(tenant, tenant.owner)]
        assert kinds == [("resumed", routine.id), ("paused_by_policy", routine.id)]

    async def test_a_resume_that_settles_an_open_suggestion_counts_by_itself(
        self, tenant: Tenant
    ) -> None:
        routine = await tenant.routine(await tenant.agent())
        await _suggest(tenant, "routine", routine.id, rule="routine_paused", params={"days": 45})
        await _audit(
            tenant,
            "agent.trigger_resumed",
            actor=tenant.owner,
            target_type="agent",
            target_id=routine.agent_id,
            details={"trigger_id": str(routine.id)},
        )

        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.resource_id, item.reason) == (
            "resumed",
            routine.id,
            "routine_paused",
        )

    async def test_a_source_switched_back_on_resumes_its_base_and_off_still_pauses_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        source = await _source(tenant, base)
        await _suggest(tenant, "knowledge_base", base.id, rule="knowledge_unsearched")
        service = SyncSourceService(db)

        await service.update_source(
            str(source.id), SyncSourceUpdate(is_active=False), ctx=tenant.owner
        )
        await service.update_source(
            str(source.id), SyncSourceUpdate(is_active=True), ctx=tenant.owner
        )

        kinds = [(item.kind, item.resource_id) for item in await _history(tenant, tenant.owner)]
        assert kinds == [("resumed", base.id), ("paused", base.id)]
        assert await _actions(db, "housekeeping.finding_resolved") == []

    async def test_switching_a_bot_back_on_is_audited_and_listed_after_its_switch_off(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        bot = await _bot(db, tenant)
        await _suggest(tenant, "channel_bot", bot.id, rule="no_message")
        bots = ChannelBotService(db, tenant.org.id)

        await bots.deactivate(bot.id, tenant.owner)
        await bots.activate(bot.id, tenant.owner)

        [row] = await _actions(db, "channel.bot.activated")
        assert (row.actor_user_id, row.details) == (tenant.owner.user_id, {"name": bot.name})
        kinds = [item.kind for item in await _history(tenant, tenant.owner)]
        assert kinds == ["resumed", "deactivated"]

    async def test_a_type_filter_keeps_that_type_s_restores(self, tenant: Tenant) -> None:
        agent = await tenant.agent()
        await _suggest(tenant, "agent", agent.id)
        await _archived_then_restored(tenant, agent.id)
        service = HousekeepingService(tenant.db)

        agents = await service.history(tenant.owner, resource_type="agent")
        routines = await service.history(tenant.owner, resource_type="routine")

        assert [item.kind for item in agents.items] == ["restored", "archived"]
        assert routines.items == []


class TestNames:
    async def test_an_archive_records_the_agent_s_name(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()

        await AgentRegistryService(db).archive(tenant.owner, agent.id)

        [row] = await _actions(db, "agent.archived")
        assert row.details == {"name": agent.name}

    async def test_a_gone_resource_s_earlier_entries_borrow_the_name_a_later_one_recorded(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        name = agent.name
        await _suggest(tenant, "agent", agent.id)
        await _audit(
            tenant, "agent.archived", actor=tenant.owner, target_type="agent", target_id=agent.id
        )
        await _audit(
            tenant,
            "agent.deleted",
            actor=tenant.owner,
            target_type="agent",
            target_id=agent.id,
            details={"name": name},
        )
        await db.delete(agent)
        await db.flush()

        listed = [(item.kind, item.resource_name) for item in await _history(tenant, tenant.owner)]
        assert listed == [("deleted", name), ("archived", name)]


class TestWhoActed:
    async def _archived(
        self, tenant: Tenant, details: dict[str, object] | None, *, actor: bool = True
    ) -> HousekeepingHistoryItem:
        agent = await tenant.agent()
        await _suggest(tenant, "agent", agent.id)
        await _audit(
            tenant,
            "agent.archived",
            actor=tenant.owner if actor else None,
            target_type="agent",
            target_id=agent.id,
            details=details,
        )
        [item] = [i for i in await _history(tenant, tenant.owner) if i.resource_id == agent.id]
        return item

    @pytest.mark.parametrize(
        ("folded", "via"),
        [
            (
                {"via_api_key": {"id": "k", "prefix": "ak_12ab"}},
                HousekeepingVia(kind="api_key", label="ak_12ab"),
            ),
            (
                {
                    "via_api_key": {
                        "id": "k",
                        "prefix": "ak_9",
                        "name": "AI Architect",
                        "internal": True,
                    }
                },
                HousekeepingVia(kind="assistant", label="AI Architect"),
            ),
            (
                {"via_api_key": {"id": "k", "prefix": "ak_7", "ai_client": True}},
                HousekeepingVia(kind="ai_client"),
            ),
            ({}, None),
        ],
    )
    async def test_says_what_a_person_acted_through(
        self, tenant: Tenant, folded: dict[str, object], via: HousekeepingVia | None
    ) -> None:
        item = await self._archived(tenant, folded)

        assert (item.actor_user_id, item.via, item.system) == (tenant.owner.user_id, via, False)

    async def test_names_the_routine_a_person_acted_through_while_it_exists(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await tenant.routine(await tenant.agent())
        gone = uuid.uuid4()

        named = await self._archived(tenant, {"via_trigger": {"id": str(routine.id)}})
        unnamed = await self._archived(tenant, {"via_trigger": {"id": str(gone)}})

        assert named.via == HousekeepingVia(kind="routine", label=routine.name)
        assert unnamed.via == HousekeepingVia(kind="routine")

    async def test_an_entry_nobody_made_is_housekeeping_s_only_when_housekeeping_wrote_it(
        self, tenant: Tenant
    ) -> None:
        unnamed = await self._archived(tenant, None, actor=False)
        routine = await tenant.routine(await tenant.agent())
        await _audit(
            tenant,
            "housekeeping.policy_paused",
            actor=None,
            target_type="routine",
            target_id=routine.id,
        )

        policy = [i for i in await _history(tenant, tenant.owner) if i.resource_id == routine.id]
        assert (unnamed.actor_user_id, unnamed.system) == (None, True)
        assert [(i.kind, i.system) for i in policy] == [("paused_by_policy", False)]

    async def test_a_key_an_ai_client_was_granted_is_folded_in_as_one(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        key = uuid.uuid4()
        set_api_key(key, "ak_client", ai_client=True)
        try:
            await _audit(
                tenant, "agent.archived", actor=tenant.owner, target_type="agent", target_id=key
            )
        finally:
            audit_module._api_key.set(None)

        [row] = await _actions(db, "agent.archived")
        assert row.details == {
            "via_api_key": {"id": str(key), "prefix": "ak_client", "ai_client": True}
        }


class TestAPlannedPause:
    async def _planned(
        self,
        tenant: Tenant,
        routine_id: uuid.UUID,
        *,
        closed_days: int | None,
        done_days: int | None = None,
    ) -> HousekeepingPlannedAction:
        action = await housekeeping_repo.add_planned_action(
            tenant.db,
            organization_id=tenant.org.id,
            resource_type="routine",
            resource_id=routine_id,
            rule="routine_unread",
            params={"days": 40},
            warned_at=_days_ago(5),
            due_at=_days_ago(-2),
        )
        action.done_at = None if done_days is None else _days_ago(done_days)
        action.closed_at = None if closed_days is None else _days_ago(closed_days)
        await tenant.db.flush()
        return action

    async def _paused_by_hand(self, tenant: Tenant, routine_id: uuid.UUID, agent_id: uuid.UUID):
        await _audit(
            tenant,
            "agent.trigger_paused",
            actor=tenant.owner,
            target_type="agent",
            target_id=agent_id,
            details={"trigger_id": str(routine_id)},
        )

    async def test_a_pause_by_hand_counts_while_one_is_planned_after_its_suggestion_closed(
        self, tenant: Tenant
    ) -> None:
        routine = await tenant.routine(await tenant.agent())
        await _suggest(tenant, "routine", routine.id, rule="routine_unread", closed_days=3)
        planned = await self._planned(tenant, routine.id, closed_days=None)

        await self._paused_by_hand(tenant, routine.id, routine.agent_id)

        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.resource_id, item.actor_user_id) == (
            "paused",
            routine.id,
            tenant.owner.user_id,
        )
        assert (item.reason, item.params) == (
            "pause_planned",
            {"due_at": planned.due_at.isoformat()},
        )
        assert item.due_at is None

    async def test_an_archive_after_housekeeping_paused_it_says_housekeeping_paused_it(
        self, tenant: Tenant
    ) -> None:
        routine = await tenant.routine(await tenant.agent())
        await _suggest(tenant, "routine", routine.id, rule="routine_unread", closed_days=2)
        await self._planned(tenant, routine.id, closed_days=None, done_days=2)

        await _audit(
            tenant,
            "agent.trigger_archived",
            actor=tenant.owner,
            target_type="agent",
            target_id=routine.agent_id,
            details={"trigger_id": str(routine.id)},
        )

        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.reason, item.params) == (
            "archived",
            "paused_by_housekeeping",
            {},
        )

    async def test_a_planned_pause_already_called_off_does_not_count_it(
        self, tenant: Tenant
    ) -> None:
        routine = await tenant.routine(await tenant.agent())
        await self._planned(tenant, routine.id, closed_days=1)

        await self._paused_by_hand(tenant, routine.id, routine.agent_id)

        assert await _history(tenant, tenant.owner) == []


class TestWhatWasPlanned:
    async def test_a_key_s_warning_and_its_withdrawal_are_listed_for_its_owner(
        self, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        member = await tenant.person("member")
        key = await _key(tenant, owner=member, used_days=85)
        policy = ApiKeyRevocationPolicy(tenant.db)
        await policy.apply(tenant.org.id, now=NOW)
        key.last_used_at = NOW + timedelta(days=1)
        await tenant.db.flush()

        await policy.apply(tenant.org.id, now=NOW + timedelta(days=2))

        withdrawn, planned = await _history(tenant, member)
        assert (planned.kind, planned.resource_id, planned.actor_user_id, planned.system) == (
            "revocation_planned",
            key.id,
            None,
            False,
        )
        assert (planned.days, planned.due_at, planned.resource_name) == (
            85,
            NOW + timedelta(days=7),
            key.name,
        )
        assert (withdrawn.kind, withdrawn.reason, withdrawn.due_at) == (
            "revocation_withdrawn",
            "used",
            None,
        )
        [row] = await _actions(tenant.db, "housekeeping.key_revocation_planned")
        assert (row.details or {})["warned"] == [str(member.user_id)]

    async def test_a_standing_warning_reads_the_day_its_key_is_revoked_now(
        self, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        member = await tenant.person("member")
        key = await _key(tenant, owner=member, used_days=89)
        policy = ApiKeyRevocationPolicy(tenant.db)
        await policy.apply(tenant.org.id, now=NOW)
        await _policy(tenant, days=100)
        await policy.apply(tenant.org.id, now=NOW + timedelta(days=5))

        [planned] = [item for item in await _history(tenant, member) if item.resource_id == key.id]
        [coming] = (await HousekeepingService(tenant.db).planned_actions(member)).items
        assert planned.kind == "revocation_planned"
        assert planned.due_at == coming.due_at == NOW + timedelta(days=11)
        [row] = await _actions(tenant.db, "housekeeping.key_revocation_planned")
        assert (row.details or {})["due_at"] == (NOW + timedelta(days=7)).isoformat()

    async def test_a_warning_given_again_leaves_the_first_with_the_day_it_named(
        self, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        member = await tenant.person("member")
        key = await _key(tenant, owner=member, used_days=85)
        policy = ApiKeyRevocationPolicy(tenant.db)
        await policy.apply(tenant.org.id, now=NOW)
        await _policy(tenant, days=200)
        await policy.apply(tenant.org.id, now=NOW + timedelta(days=1))
        await _policy(tenant, days=90)
        await policy.apply(tenant.org.id, now=NOW + timedelta(days=2))
        await _policy(tenant, days=95)

        planned = [
            item.due_at
            for item in await _history(tenant, member)
            if item.resource_id == key.id and item.kind == "revocation_planned"
        ]
        assert planned == [NOW + timedelta(days=10), NOW + timedelta(days=7)]

    async def test_a_warning_the_policy_no_longer_backs_reads_the_day_it_named(
        self, tenant: Tenant
    ) -> None:
        await _policy(tenant, days=90)
        member = await tenant.person("member")
        key = await _key(tenant, owner=member, used_days=89)
        await ApiKeyRevocationPolicy(tenant.db).apply(tenant.org.id, now=NOW)
        await _policy(tenant, days=100, enabled=False)

        [planned] = [item for item in await _history(tenant, member) if item.resource_id == key.id]
        assert planned.due_at == NOW + timedelta(days=7)

    async def test_the_nightly_pass_records_a_pause_it_calls_off(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        routine.is_active = False
        routine.archived_at = NOW
        await db.flush()

        await _pass(tenant, 1)

        [row] = await _actions(db, "housekeeping.pause_called_off")
        assert (row.actor_user_id, row.target_id, (row.details or {})["reason"]) == (
            None,
            str(routine.id),
            "gone",
        )
        [planned] = await _actions(db, "housekeeping.pause_planned")
        assert (planned.details or {})["warned"] == [str(routine.created_by_user_id)]


async def _told(db: AsyncSession, wording: str) -> list[Notification]:
    rows = await db.scalars(select(Notification))
    return [row for row in rows if (row.render_context or {}).get("wording") == wording]


class TestAFailure:
    async def test_a_pause_that_fails_is_listed_and_retried_without_undoing_the_rest(
        self, db: AsyncSession, tenant: Tenant, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        broken = await _unread(tenant)
        fine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        pause = AgentTriggerService.pause_unread

        async def pause_unless_broken(self: AgentTriggerService, trigger: AgentTrigger) -> None:
            if trigger.id == broken.id:
                raise RuntimeError("secret provider detail")
            await pause(self, trigger)

        monkeypatch.setattr(AgentTriggerService, "pause_unread", pause_unless_broken)

        await _pass(tenant, 7)

        await db.refresh(broken)
        await db.refresh(fine)
        assert (broken.is_active, fine.is_active) == (True, False)
        [action] = await _planned_actions(db, broken.id)
        assert (action.done_at, action.closed_at) == (None, None)
        [row] = await _actions(db, "housekeeping.policy_pause_failed")
        assert row.details == {
            "rule": "routine_unread",
            "name": broken.name,
            "resource_type": "routine",
            "resource_id": str(broken.id),
            "error": "RuntimeError",
        }
        failed = [i for i in await _history(tenant, tenant.owner) if i.kind == "pause_failed"]
        assert [(i.resource_id, i.actor_user_id, i.system) for i in failed] == [
            (broken.id, None, False)
        ]
        [note] = await _told(db, "housekeeping_pause_failed")
        assert note.recipient_user_id == tenant.owner.user_id
        assert "secret provider detail" not in str(note.render_context) + str(row.details)

    async def test_a_revocation_that_fails_is_listed_and_retried_without_undoing_the_rest(
        self, db: AsyncSession, tenant: Tenant, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await _policy(tenant, days=90)
        broken = await _key(tenant, used_days=85)
        fine = await _key(tenant, used_days=85)
        policy = ApiKeyRevocationPolicy(db)
        await policy.apply(tenant.org.id, now=NOW)
        update = api_key_repo.update

        async def update_unless_broken(
            db: AsyncSession, *, key: ApiKey, update_data: dict[str, object]
        ) -> ApiKey:
            if key.id == broken.id and "revoked_at" in update_data:
                raise RuntimeError("secret detail")
            return await update(db, key=key, update_data=update_data)

        monkeypatch.setattr(api_key_repo, "update", update_unless_broken)

        result = await policy.apply(tenant.org.id, now=NOW + timedelta(days=8))

        assert result.revoked == 1
        await db.refresh(broken)
        await db.refresh(fine)
        assert (broken.revoked_at, broken.auto_revoke_warned_at) == (None, NOW)
        assert fine.revoked_at is not None
        [row] = await _actions(db, "housekeeping.key_revoke_failed")
        assert row.details == {
            "name": broken.name,
            "prefix": broken.prefix,
            "error": "RuntimeError",
        }
        failed = [i for i in await _history(tenant, tenant.owner) if i.kind == "revoke_failed"]
        assert [(i.resource_id, i.resource_name) for i in failed] == [(broken.id, broken.name)]
        [note] = await _told(db, "api_key_revoke_failed")
        assert note.render_context == {"wording": "api_key_revoke_failed", "key_name": broken.name}

    async def test_a_failure_in_an_organization_without_an_owner_or_admin_tells_no_one(
        self, db: AsyncSession, tenant: Tenant, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        member = await tenant.person("member")
        await _policy(tenant, days=90)
        broken = await _key(tenant, owner=member, used_days=85)
        policy = ApiKeyRevocationPolicy(db)
        await policy.apply(tenant.org.id, now=NOW)
        await db.execute(
            delete(OrganizationMember).where(
                OrganizationMember.organization_id == tenant.org.id,
                OrganizationMember.user_id != member.user_id,
            )
        )

        update = api_key_repo.update

        async def refuse_revoking(
            db: AsyncSession, *, key: ApiKey, update_data: dict[str, object]
        ) -> ApiKey:
            if "revoked_at" in update_data:
                raise RuntimeError("secret detail")
            return await update(db, key=key, update_data=update_data)

        monkeypatch.setattr(api_key_repo, "update", refuse_revoking)

        await policy.apply(tenant.org.id, now=NOW + timedelta(days=8))

        assert [row.target_id for row in await _actions(db, "housekeeping.key_revoke_failed")] == [
            str(broken.id)
        ]
        assert await _told(db, "api_key_revoke_failed") == []


class TestAKeepRunningOut:
    async def _kept(
        self, tenant: Tenant, *, archived_days: int
    ) -> tuple[uuid.UUID, HousekeepingKeep]:
        agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=archived_days)
        service = HousekeepingService(tenant.db)
        await service.compute(tenant.org.id, now=NOW)
        keep = await service.record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="agent", resource_id=agent.id, reason="seasonal", duration="3m"
            ),
        )
        return agent.id, keep

    async def test_lets_its_suggestion_back_and_is_listed_with_the_date_it_ended(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent_id, keep = await self._kept(tenant, archived_days=181)
        assert keep.expires_at is not None
        kept_until = keep.expires_at
        keep.expires_at = NOW - timedelta(days=1)
        await db.flush()

        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        for finding in await housekeeping_repo.open_findings(db, organization_id=tenant.org.id):
            finding.closed_at = NOW
        await db.flush()
        await service.compute(tenant.org.id, now=NOW + timedelta(days=1))

        assert len(await housekeeping_repo.open_findings(db, organization_id=tenant.org.id)) == 1
        [row] = await _actions(db, "housekeeping.keep_expired")
        assert row.actor_user_id is None
        assert row.details is not None and row.details["rules"] == ["archived_long"]
        ended, kept = await _history(tenant, tenant.owner)
        assert (ended.kind, ended.resource_id, ended.actor_user_id, ended.system) == (
            "keep_expired",
            agent_id,
            None,
            False,
        )
        assert (ended.reason, ended.until) == ("seasonal", NOW - timedelta(days=1))
        assert (kept.kind, kept.until) == ("kept", kept_until)

    async def test_that_lets_nothing_back_is_not_listed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        _, keep = await self._kept(tenant, archived_days=10)
        keep.expires_at = NOW - timedelta(days=1)
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _actions(db, "housekeeping.keep_expired") == []
        assert [item.kind for item in await _history(tenant, tenant.owner)] == ["kept"]


class TestAMemberRemoved:
    async def test_their_flagged_key_is_listed_as_revoked_by_removing_them(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        flagged = await _key(tenant, owner=member)
        quiet = await _key(tenant, owner=member, used_days=1)
        await _suggest(tenant, "api_key", flagged.id, rule="api_key_unused")
        assert member.user_id is not None and tenant.owner.user_id is not None

        await MemberService(db).remove(tenant.org.id, member.user_id, tenant.owner.user_id)

        rows = await _actions(db, "api_key.revoked")
        assert sorted(str(row.target_id) for row in rows) == sorted(
            [str(flagged.id), str(quiet.id)]
        )
        assert {row.actor_user_id for row in rows} == {tenant.owner.user_id}
        assert all(
            row.details is not None and row.details["reason"] == "member_removed" for row in rows
        )
        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.resource_id, item.actor_user_id, item.via) == (
            "revoked",
            flagged.id,
            tenant.owner.user_id,
            HousekeepingVia(kind="member_removed"),
        )
        assert item.reason == "api_key_unused"

    async def test_one_who_leaves_is_named_as_leaving(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        key = await _key(tenant, owner=member)
        await _suggest(tenant, "api_key", key.id, rule="api_key_unused")
        assert member.user_id is not None

        await MemberService(db).leave(tenant.org.id, member.user_id)

        [row] = await _actions(db, "api_key.revoked")
        assert row.details is not None and row.details["reason"] == "member_left"
        [item] = await _history(tenant, tenant.owner)
        assert (item.actor_user_id, item.via) == (
            member.user_id,
            HousekeepingVia(kind="member_left"),
        )

    async def test_a_sync_that_removes_them_names_nobody(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        key = await _key(tenant, owner=member)
        await _suggest(tenant, "api_key", key.id, rule="api_key_unused")
        assert member.user_id is not None
        membership = await member_repo.get(
            db, organization_id=tenant.org.id, user_id=member.user_id
        )
        assert membership is not None

        await end_membership(db, membership, actor_user_id=None)

        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.actor_user_id, item.system, item.via) == (
            "revoked",
            None,
            True,
            HousekeepingVia(kind="member_removed"),
        )


class TestAnAccountDeleted:
    async def test_keeps_the_entries_counted_about_its_resources_and_erases_its_suggestions(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        assert member.user_id is not None
        routine = await tenant.routine(await tenant.agent())
        finding = await housekeeping_repo.add_finding(
            db,
            organization_id=tenant.org.id,
            resource_type="routine",
            resource_id=routine.id,
            rule="routine_unread",
            reason_key="unread",
            params={"days": 40},
            estimated_monthly_usd=None,
            owner_user_id=member.user_id,
            evidence_as_of=_days_ago(10),
            now=_days_ago(10),
        )
        await _audit(
            tenant,
            "agent.trigger_paused",
            actor=tenant.owner,
            target_type="agent",
            target_id=routine.agent_id,
            details={"trigger_id": str(routine.id)},
        )
        [row] = await _actions(db, "agent.trigger_paused")
        assert row.details is not None and row.details["housekeeping"] == {
            "finding_id": str(finding.id),
            "rule": "routine_unread",
        }

        routine_id = routine.id
        await db.execute(delete(User).where(User.id == member.user_id))

        assert (
            await db.scalar(
                select(HousekeepingFinding.id).where(HousekeepingFinding.id == finding.id)
            )
            is None
        )
        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.resource_id) == ("paused", routine_id)

    async def test_an_action_with_nothing_open_records_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await tenant.routine(await tenant.agent())

        await _audit(
            tenant,
            "agent.trigger_paused",
            actor=tenant.owner,
            target_type="agent",
            target_id=routine.agent_id,
            details={"trigger_id": str(routine.id)},
        )
        await _audit(
            tenant,
            "agent.trigger_paused",
            actor=tenant.owner,
            target_type="agent",
            target_id=routine.agent_id,
        )

        assert all(
            row.details is None or "housekeeping" not in row.details
            for row in await _actions(db, "agent.trigger_paused")
        )


class TestARoutineEntryWithNoActor:
    async def test_reaches_the_routine_s_owner_and_nobody_else(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        owner = await tenant.person("member")
        other = await tenant.person("member")
        routine = await tenant.routine(await tenant.agent(), creator=owner)
        await _suggest(tenant, "routine", routine.id, rule="routine_unread")

        await _audit(
            tenant,
            "agent.trigger_paused",
            actor=None,
            target_type="agent",
            target_id=routine.agent_id,
            details={"trigger_id": str(routine.id)},
        )

        [item] = (await HousekeepingService(db).history(owner)).items
        assert (item.kind, item.resource_id, item.actor_user_id) == ("paused", routine.id, None)
        assert (await HousekeepingService(db).history(other)).items == []


class TestNever:
    async def test_is_in_its_author_s_own_history_alone_once_per_change(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        routine = await tenant.routine(await tenant.agent(), creator=member, name="Old digest")
        service = HousekeepingService(db)

        await service.mute(member, "routine", routine.id)
        await service.mute(member, "routine", routine.id)
        await service.unmute(member, "routine", routine.id)
        await service.unmute(member, "routine", routine.id)

        own = (await service.history(member)).items
        assert [(item.kind, item.resource_id, item.resource_name) for item in own] == [
            ("unmuted", routine.id, "Old digest"),
            ("muted", routine.id, "Old digest"),
        ]
        assert all(item.reason is None for item in own)
        assert (await service.history(tenant.owner)).items == []
        assert (await service.history(tenant.owner, own=True)).items == []
        assert (await service.history(tenant.owner, actor_user_id=member.user_id)).items == []


class TestRemindMeLater:
    async def test_is_in_its_author_s_own_history_alone_with_when_it_comes_back(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        routine = await tenant.routine(
            await tenant.agent(), creator=member, name="Old digest", is_active=True
        )
        finding = await housekeeping_repo.add_finding(
            db,
            organization_id=tenant.org.id,
            resource_type="routine",
            resource_id=routine.id,
            rule="routine_unread",
            reason_key="routine_unread",
            params={"days": 40},
            estimated_monthly_usd=None,
            owner_user_id=member.user_id,
            evidence_as_of=_days_ago(10),
            now=_days_ago(10),
        )
        service = HousekeepingService(db)

        snoozed = await service.snooze(member, finding.id, "1w")
        await service.unsnooze(member, finding.id)
        await service.unsnooze(member, finding.id)

        own = (await service.history(member)).items
        assert [(item.kind, item.resource_id, item.resource_name) for item in own] == [
            ("unsnoozed", routine.id, "Old digest"),
            ("snoozed", routine.id, "Old digest"),
        ]
        assert own[1].until == snoozed.until
        assert own[1].reason == "routine_unread"
        assert own[0].until is None
        assert (await service.history(tenant.owner)).items == []
        assert (await service.history(tenant.owner, actor_user_id=member.user_id)).items == []
