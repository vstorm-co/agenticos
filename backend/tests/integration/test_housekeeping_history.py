"""Housekeeping's history against a real database.

What a mock cannot show: that an archive or a revocation counts only when the
resource had a suggestion open at that moment, that a member reads what they did
and what the policy did to their own key or routine while whoever manages the
organization's settings reads everything, that another organization's entries
never appear, and that each pause called off leaves an entry saying why.
"""

import uuid

import pytest
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import ValidationError
from app.core.permissions import AuthContext
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.housekeeping import HousekeepingFinding
from app.repositories import housekeeping_repo
from app.schemas.housekeeping import HousekeepingHistoryItem, HousekeepingKeepCreate
from app.services.channel_bot import ChannelBotService
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import Tenant, _days_ago
from tests.integration.test_housekeeping_access import _key
from tests.integration.test_housekeeping_auto_pause import _pass, _switch, _unread
from tests.integration.test_housekeeping_channels import _bot
from tests.integration.test_housekeeping_evals import Suites
from tests.integration.test_housekeeping_knowledge import _base
from tests.integration.test_housekeeping_skills import _fork, _skill

pytestmark = pytest.mark.anyio

AUTO_REVOKE: dict[str, object] = {
    "policy": "housekeeping.key_auto_revoke_policy",
    "unused_days": 120,
}


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _history(
    tenant: Tenant, caller: AuthContext, *, own: bool = False
) -> list[HousekeepingHistoryItem]:
    return (await HousekeepingService(tenant.db).history(caller, own=own)).items


async def _suggest(
    tenant: Tenant,
    resource_type: str,
    resource_id: uuid.UUID,
    *,
    closed_days: int | None = None,
    rule: str = "archived_long",
    params: dict[str, JsonValue] | None = None,
) -> HousekeepingFinding:
    finding = await housekeeping_repo.add_finding(
        tenant.db,
        organization_id=tenant.org.id,
        resource_type=resource_type,
        resource_id=resource_id,
        rule=rule,
        reason_key=rule,
        params={"days": 200} if params is None else params,
        estimated_monthly_usd=None,
        owner_user_id=None,
        evidence_as_of=_days_ago(10),
        now=_days_ago(10),
    )
    if closed_days is not None:
        finding.closed_at = _days_ago(closed_days)
        await tenant.db.flush()
    return finding


async def _audit(
    tenant: Tenant,
    action: str,
    *,
    actor: AuthContext | None,
    target_type: str,
    target_id: uuid.UUID,
    details: dict[str, object] | None = None,
) -> None:
    await record_audit(
        tenant.db,
        actor_user_id=None if actor is None else actor.user_id,
        organization_id=tenant.org.id,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        details=details,
    )


async def _revoked_by_policy(tenant: Tenant, key: ApiKey) -> None:
    await _audit(
        tenant,
        "api_key.revoked",
        actor=None,
        target_type="api_key",
        target_id=key.id,
        details={"name": key.name, "prefix": key.prefix, **AUTO_REVOKE},
    )


class TestWhatCounts:
    async def test_an_archive_counts_only_while_the_resource_had_a_suggestion_open(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        suggested = await tenant.agent()
        never = await tenant.agent()
        earlier = await tenant.agent()
        await _suggest(tenant, "agent", suggested.id)
        await _suggest(tenant, "agent", earlier.id, closed_days=2)
        for agent in (suggested, never, earlier):
            await _audit(
                tenant,
                "agent.archived",
                actor=tenant.owner,
                target_type="agent",
                target_id=agent.id,
            )

        [item] = await _history(tenant, tenant.owner)

        assert (item.kind, item.resource_type, item.resource_id) == (
            "archived",
            "agent",
            suggested.id,
        )
        assert (item.actor_user_id, item.resource_name) == (tenant.owner.user_id, suggested.name)
        assert (item.reason, item.days, item.params) == ("archived_long", 200, {"days": 200})

    async def test_a_cost_stays_out_of_the_reason_for_whoever_may_not_see_money(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(owner=member)
        routine = await tenant.routine(agent)
        await _suggest(
            tenant,
            "routine",
            routine.id,
            rule="routine_cadence",
            params={"days": 40, "cost_30d": "12.50"},
        )
        await _audit(
            tenant,
            "agent.trigger_paused",
            actor=member,
            target_type="agent",
            target_id=agent.id,
            details={"trigger_id": str(routine.id)},
        )

        [theirs] = await _history(tenant, member)
        [everything] = await _history(tenant, tenant.owner)

        assert (theirs.reason, theirs.days, theirs.params) == ("routine_cadence", 40, {"days": 40})
        assert everything.params == {"days": 40, "cost_30d": "12.50"}

    async def test_a_costly_models_earlier_per_run_amounts_stay_hidden_too(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(owner=member)
        earlier: dict[str, JsonValue] = {
            "runs": 9,
            "days": 30,
            "profile": "Opus",
            "cheaper_profile": "Sonnet",
            "per_run_usd": "1.12",
            "cheaper_per_run_usd": "0.40",
        }
        await _suggest(tenant, "agent", agent.id, rule="agent_expensive_model", params=earlier)
        await _audit(
            tenant,
            "housekeeping.finding_resolved",
            actor=member,
            target_type="agent",
            target_id=agent.id,
            details={
                "rule": "agent_expensive_model",
                "reason": "expensive_model",
                "params": earlier,
                "change": "model",
            },
        )
        service = HousekeepingService(db)
        without = {"runs": 9, "days": 30, "profile": "Opus", "cheaper_profile": "Sonnet"}

        [finding] = (await service.findings(member, rule="agent_expensive_model")).items
        [entry] = await _history(tenant, member)
        [everything] = await _history(tenant, tenant.owner)

        assert finding.params == without
        assert (entry.kind, entry.params) == ("resolved", without)
        assert everything.params == earlier

    async def test_a_routine_is_found_by_the_id_its_agents_entry_carries(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        routine = await tenant.routine(agent)
        await _suggest(tenant, "routine", routine.id)
        await _audit(
            tenant,
            "agent.trigger_paused",
            actor=tenant.owner,
            target_type="agent",
            target_id=agent.id,
            details={"trigger_id": str(routine.id)},
        )

        [item] = await _history(tenant, tenant.owner)

        assert (item.kind, item.resource_type, item.resource_id, item.resource_name) == (
            "paused",
            "routine",
            routine.id,
            "Daily digest",
        )

    async def test_a_sync_switched_off_pauses_its_base_and_switched_on_resumes_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        await _suggest(tenant, "knowledge_base", base.id)
        for switched in (True, False):
            await _audit(
                tenant,
                "sync_source.updated",
                actor=tenant.owner,
                target_type="sync_source",
                target_id=uuid.uuid4(),
                details={
                    "knowledge_base_id": str(base.id),
                    "fields": ["is_active"],
                    "is_active": switched,
                },
            )

        kinds = [(item.kind, item.resource_id) for item in await _history(tenant, tenant.owner)]

        assert kinds == [("paused", base.id), ("resumed", base.id)]

    async def test_a_deleted_resource_keeps_the_name_its_entry_recorded(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        gone = uuid.uuid4()
        await _suggest(tenant, "secret", gone)
        await _audit(
            tenant,
            "secret.deleted",
            actor=tenant.owner,
            target_type="secret",
            target_id=gone,
            details={"name": "OLD_TOKEN"},
        )

        [item] = await _history(tenant, tenant.owner)

        assert (item.kind, item.resource_name) == ("deleted", "OLD_TOKEN")

    async def test_the_policy_pauses_with_nobody_named_and_says_how_long_it_was_unused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        await _pass(tenant, 7)

        paused, planned, settings = await _history(tenant, tenant.owner)

        assert (paused.kind, paused.actor_user_id, paused.resource_id, paused.days) == (
            "paused_by_policy",
            None,
            routine.id,
            207,
        )
        assert (planned.kind, planned.actor_user_id, planned.system, planned.days) == (
            "pause_planned",
            None,
            False,
            200,
        )
        assert planned.due_at is not None
        assert (settings.kind, settings.actor_user_id, settings.fields) == (
            "settings_updated",
            tenant.owner.user_id,
            ["auto_pause"],
        )
        assert settings.resource_type is None


class TestCallingOff:
    async def _planned(self, tenant: Tenant) -> uuid.UUID:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        return routine.id

    async def _called_off(self, db: AsyncSession, target: uuid.UUID) -> AppAdminAuditLog:
        [row] = await db.scalars(
            select(AppAdminAuditLog).where(
                AppAdminAuditLog.action == "housekeeping.pause_called_off",
                AppAdminAuditLog.target_id == str(target),
            )
        )
        return row

    async def test_keeping_it_records_who_called_the_pause_off(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine_id = await self._planned(tenant)

        await HousekeepingService(db).record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="routine",
                resource_id=routine_id,
                reason="seasonal",
                duration="never",
            ),
        )

        row = await self._called_off(db, routine_id)
        assert row.actor_user_id == tenant.owner.user_id
        assert row.details == {
            "rule": "routine_unread",
            "reason": "kept",
            "resource_type": "routine",
            "resource_id": str(routine_id),
        }
        kept, called_off = (await _history(tenant, tenant.owner))[:2]
        assert (called_off.kind, called_off.reason, called_off.resource_name) == (
            "pause_called_off",
            "kept",
            "Daily digest",
        )
        assert (kept.kind, kept.reason) == ("kept", "seasonal")

    async def test_pausing_by_hand_calls_it_off_with_nobody_named(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine_id = await self._planned(tenant)
        routine = await db.get(AgentTrigger, routine_id)
        assert routine is not None
        routine.is_active = False
        await db.flush()

        await HousekeepingService(db).reconsider(
            tenant.org.id,
            resource_type="routine",
            resource_id=routine_id,
            actor_user_id=None,
            change=None,
        )

        row = await self._called_off(db, routine_id)
        assert (row.actor_user_id, (row.details or {})["reason"]) == (None, "paused")

    async def test_switching_the_policy_off_records_who_did(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine_id = await self._planned(tenant)

        await _switch(tenant, on=False)

        row = await self._called_off(db, routine_id)
        assert (row.actor_user_id, (row.details or {})["reason"]) == (
            tenant.owner.user_id,
            "policy_off",
        )


class TestWhoReads:
    async def test_a_member_reads_their_own_and_the_policys_on_their_key(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        colleague = await tenant.person("member")
        mine = await _key(tenant, owner=member)
        theirs = await _key(tenant, owner=colleague)
        await _revoked_by_policy(tenant, mine)
        await _revoked_by_policy(tenant, theirs)
        for person, key in ((member, mine), (colleague, theirs)):
            await _audit(
                tenant,
                "housekeeping.keep_recorded",
                actor=person,
                target_type="api_key",
                target_id=key.id,
                details={"reason": "seasonal", "expires_at": None},
            )
        await _switch(tenant)

        read = await _history(tenant, member)
        assert [(item.kind, item.resource_id) for item in read] == [
            ("kept", mine.id),
            ("revoked_by_policy", mine.id),
        ]
        assert read[1].days == 120
        assert len(await _history(tenant, tenant.owner)) == 5

    async def test_an_admin_reads_everything(self, db: AsyncSession, tenant: Tenant) -> None:
        admin = await tenant.person("admin")
        member = await tenant.person("member")
        await _revoked_by_policy(tenant, await _key(tenant, owner=member))
        await _switch(tenant)

        assert {item.kind for item in await _history(tenant, admin)} == {
            "revoked_by_policy",
            "settings_updated",
        }

    async def test_an_admin_asking_for_their_own_part_reads_only_that(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await _revoked_by_policy(tenant, await _key(tenant, owner=member))
        await _revoked_by_policy(tenant, await _key(tenant, owner=tenant.owner))
        await _switch(tenant)

        own = await _history(tenant, tenant.owner, own=True)
        assert [item.kind for item in own] == ["settings_updated", "revoked_by_policy"]
        assert len(await _history(tenant, tenant.owner)) == 3

    async def test_a_revocation_by_a_person_is_not_the_policys(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        key = await _key(tenant, owner=member)
        await _suggest(tenant, "api_key", key.id)
        await _audit(
            tenant,
            "api_key.revoked",
            actor=tenant.owner,
            target_type="api_key",
            target_id=key.id,
            details=AUTO_REVOKE,
        )

        [item] = await _history(tenant, tenant.owner)
        assert (item.kind, item.actor_user_id) == ("revoked", tenant.owner.user_id)
        assert await _history(tenant, member) == []

    async def test_another_organizations_entries_never_appear(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        member = await tenant.person("member")
        await _revoked_by_policy(other, await _key(other))
        await _switch(other)
        await _revoked_by_policy(tenant, await _key(tenant, owner=member))

        assert [item.kind for item in await _history(tenant, tenant.owner)] == ["revoked_by_policy"]
        assert [item.kind for item in await _history(other, other.owner)] == [
            "settings_updated",
            "revoked_by_policy",
        ]
        assert [item.kind for item in await _history(tenant, member)] == ["revoked_by_policy"]

    async def test_it_is_paged_newest_first(self, db: AsyncSession, tenant: Tenant) -> None:
        keys = [await _key(tenant) for _ in range(3)]
        for key in keys:
            await _revoked_by_policy(tenant, key)
        service = HousekeepingService(db)

        page = await service.history(tenant.owner, skip=1, limit=1)
        beyond = await service.history(tenant.owner, skip=5, limit=1)

        assert [item.resource_id for item in page.items] == [keys[1].id]
        assert (page.total, beyond.items, beyond.total) == (3, [], 3)

    async def test_nobody_reads_it_without_a_person_or_the_settings(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _revoked_by_policy(tenant, await _key(tenant))
        caller = AuthContext(user_id=None, organization_id=tenant.org.id, role="member")

        assert (await HousekeepingService(db).history(caller)).total == 0


class TestFilters:
    async def _decisions(self, tenant: Tenant) -> tuple[AuthContext, ApiKey, uuid.UUID]:
        member = await tenant.person("member")
        key = await _key(tenant, owner=member)
        routine = await tenant.routine(await tenant.agent())
        await _revoked_by_policy(tenant, key)
        await _audit(
            tenant,
            "housekeeping.keep_recorded",
            actor=member,
            target_type="api_key",
            target_id=key.id,
            details={"reason": "seasonal", "expires_at": None},
        )
        await _audit(
            tenant,
            "housekeeping.keep_recorded",
            actor=tenant.owner,
            target_type="routine",
            target_id=routine.id,
            details={"reason": "seasonal", "expires_at": None},
        )
        await _switch(tenant)
        return member, key, routine.id

    async def test_an_admin_narrows_it_to_one_person_or_one_type(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member, key, routine_id = await self._decisions(tenant)
        service = HousekeepingService(db)

        by_member = await service.history(tenant.owner, actor_user_id=member.user_id)
        keys = await service.history(tenant.owner, resource_type="api_key")
        routines = await service.history(tenant.owner, resource_type="routine")
        both = await service.history(
            tenant.owner, actor_user_id=tenant.owner.user_id, resource_type="api_key"
        )

        assert [(item.kind, item.resource_id) for item in by_member.items] == [("kept", key.id)]
        assert [item.kind for item in keys.items] == ["kept", "revoked_by_policy"]
        assert keys.total == 2
        assert [(item.kind, item.resource_id) for item in routines.items] == [("kept", routine_id)]
        assert (both.items, both.total) == ([], 0)

    async def test_a_member_naming_someone_else_reads_nothing_of_theirs(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member, key, _ = await self._decisions(tenant)
        service = HousekeepingService(db)

        others = await service.history(member, actor_user_id=tenant.owner.user_id)
        routines = await service.history(member, resource_type="routine")
        keys = await service.history(member, resource_type="api_key")

        assert (others.items, routines.items) == ([], [])
        assert [(item.kind, item.resource_id) for item in keys.items] == [
            ("kept", key.id),
            ("revoked_by_policy", key.id),
        ]

    async def test_a_filter_never_reaches_another_organization(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        await self._decisions(other)

        filtered = await HousekeepingService(db).history(
            tenant.owner, actor_user_id=other.owner.user_id, resource_type="routine"
        )

        assert (filtered.items, filtered.total) == ([], 0)

    async def test_one_resource_reads_its_own_entries_and_those_on_its_parent(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        routine, sibling = await tenant.routine(agent), await tenant.routine(agent)
        for trigger in (routine, sibling):
            await _suggest(tenant, "routine", trigger.id)
            await _audit(
                tenant,
                "agent.trigger_paused",
                actor=tenant.owner,
                target_type="agent",
                target_id=agent.id,
                details={"trigger_id": str(trigger.id)},
            )
        await _audit(
            tenant,
            "housekeeping.keep_recorded",
            actor=tenant.owner,
            target_type="routine",
            target_id=routine.id,
            details={"reason": "seasonal", "expires_at": None},
        )
        service = HousekeepingService(db)

        one = await service.history(tenant.owner, resource_type="routine", resource_id=routine.id)
        agents = await service.history(tenant.owner, resource_type="agent", resource_id=agent.id)

        assert [(item.kind, item.resource_id) for item in one.items] == [
            ("kept", routine.id),
            ("paused", routine.id),
        ]
        assert one.total == 2
        assert (agents.items, agents.total) == ([], 0)

    async def test_a_deleted_routine_still_reads_its_entries_on_its_agent(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        routine, sibling = await tenant.routine(agent), await tenant.routine(agent)
        for trigger, action in (
            (routine, "agent.trigger_deleted"),
            (sibling, "agent.trigger_paused"),
        ):
            await _suggest(tenant, "routine", trigger.id)
            await _audit(
                tenant,
                action,
                actor=tenant.owner,
                target_type="agent",
                target_id=agent.id,
                details={"trigger_id": str(trigger.id)},
            )
        routine_id = routine.id
        await db.delete(routine)
        await db.flush()

        read = await HousekeepingService(db).history(
            tenant.owner, resource_type="routine", resource_id=routine_id
        )

        assert [(item.kind, item.resource_id) for item in read.items] == [("deleted", routine_id)]

    @pytest.mark.parametrize("resource_type", ["eval_suite", "skill_fork"])
    async def test_a_suite_or_a_fork_reads_only_its_own_entries_on_its_parent(
        self, db: AsyncSession, tenant: Tenant, resource_type: str
    ) -> None:
        if resource_type == "eval_suite":
            suites = Suites(db, tenant)
            agent = await tenant.agent(published=True)
            mine, sibling = await suites.suite(agent=agent), await suites.suite(agent=agent)
            action, parent_type, parent_id, key = "eval_suite.paused", "agent", agent.id, "suite_id"
        else:
            skill = await _skill(db, tenant)
            mine, sibling = await _fork(db, tenant, skill), await _fork(db, tenant, skill)
            action, parent_type, parent_id, key = (
                "skill.fork_archived",
                "skill",
                skill.id,
                "fork_id",
            )
        for resource in (mine, sibling):
            await _suggest(tenant, resource_type, resource.id)
            await _audit(
                tenant,
                action,
                actor=tenant.owner,
                target_type=parent_type,
                target_id=parent_id,
                details={key: str(resource.id)},
            )

        read = await HousekeepingService(db).history(
            tenant.owner, resource_type=resource_type, resource_id=mine.id
        )

        assert [item.resource_id for item in read.items] == [mine.id]

    async def test_a_resource_is_named_by_its_type_and_id_together(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        with pytest.raises(ValidationError):
            await HousekeepingService(db).history(tenant.owner, resource_id=uuid.uuid4())

    async def test_naming_a_resource_never_widens_what_a_member_reads(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member, _, routine_id = await self._decisions(tenant)

        read = await HousekeepingService(db).history(
            member, resource_type="routine", resource_id=routine_id
        )

        assert (read.items, read.total) == ([], 0)


class TestChannelBots:
    async def test_switching_a_bot_off_or_deleting_it_is_recorded_by_whom(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        bot = await _bot(tenant.db, tenant)
        name = bot.name
        await _suggest(tenant, "channel_bot", bot.id)
        bots = ChannelBotService(db, tenant.org.id)

        await bots.deactivate(bot.id, tenant.owner)
        await bots.delete(bot.id, tenant.owner)

        deleted, deactivated = await _history(tenant, tenant.owner)
        assert [(item.kind, item.resource_name) for item in (deleted, deactivated)] == [
            ("deleted", name),
            ("deactivated", name),
        ]
        assert deleted.actor_user_id == tenant.owner.user_id
