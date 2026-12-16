"""Housekeeping's automatic pause against a real database.

What a mock cannot show: that the warning follows a stored suggestion and is sent
once, that the pause a week later writes only `is_active` and is told apart from a
later pause by hand through the time the database recorded, that each way a
suggestion goes away cancels the plan with its own reason, and that nothing is ever
archived or deleted.
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta

import pytest
from pydantic import JsonValue
from sqlalchemy import delete, func, select, update
from sqlalchemy import event as sa_event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.housekeeping import HousekeepingFinding, HousekeepingPlannedAction
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.notification import Notification
from app.db.models.organization import OrganizationMember
from app.db.models.sync_source import SyncSource
from app.repositories import organization_repo
from app.schemas.housekeeping import (
    HousekeepingKeepCreate,
    HousekeepingSettingsUpdate,
    resolve_settings,
)
from app.services.housekeeping import HousekeepingService
from app.services.notification_center import NotificationCenterService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago
from tests.integration.test_housekeeping_knowledge import _base, _searched_at, _source
from tests.integration.test_housekeeping_routines import _read

pytestmark = pytest.mark.anyio

WEEK = timedelta(days=7)


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _switch(tenant: Tenant, *, on: bool = True, **rules: dict[str, object]) -> None:
    await HousekeepingService(tenant.db).update_settings(
        tenant.owner,
        HousekeepingSettingsUpdate.model_validate({"auto_pause": {"enabled": on}, **rules}),
    )


async def _unread(tenant: Tenant, agent: Agent | None = None) -> AgentTrigger:
    owner = agent or await tenant.agent(published=True)
    return await tenant.routine(owner, is_active=True, created_at=_days_ago(200))


async def _pass(tenant: Tenant, days: float = 0, *, late: float = 0) -> None:
    at = NOW + timedelta(days=days)
    await HousekeepingService(tenant.db).compute(
        tenant.org.id, now=at, clock=at + timedelta(days=late)
    )


async def _actions(db: AsyncSession, resource_id: uuid.UUID) -> list[HousekeepingPlannedAction]:
    rows = await db.scalars(
        select(HousekeepingPlannedAction)
        .where(HousekeepingPlannedAction.resource_id == resource_id)
        .order_by(HousekeepingPlannedAction.warned_at)
    )
    return list(rows.all())


async def _warnings(
    db: AsyncSession, recipient: uuid.UUID | None, wording: str = "housekeeping_pause_planned"
) -> list[Notification]:
    rows = await db.scalars(
        select(Notification)
        .where(
            Notification.event_type == "housekeeping_pause_planned",
            Notification.recipient_user_id == recipient,
            Notification.render_context["wording"].astext == wording,
        )
        .order_by(Notification.created_at, Notification.occurrence_id)
    )
    return list(rows.all())


async def _audits(db: AsyncSession, target: uuid.UUID) -> list[AppAdminAuditLog]:
    rows = await db.scalars(
        select(AppAdminAuditLog).where(
            AppAdminAuditLog.action == "housekeeping.policy_paused",
            AppAdminAuditLog.target_id == str(target),
        )
    )
    return list(rows.all())


async def _fresh[T: AgentTrigger | SyncSource | KnowledgeBase](db: AsyncSession, row: T) -> T:
    await db.refresh(row)
    return row


class TestSwitch:
    def test_the_policy_is_off_unless_switched_on(self) -> None:
        assert resolve_settings({}).auto_pause.enabled is False
        assert resolve_settings({"auto_pause": {"enabled": "yes"}}).auto_pause.enabled is False
        assert resolve_settings({"auto_pause": {"enabled": True}}).auto_pause.enabled is True

    async def test_switched_off_nothing_is_planned_or_paused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)

        await _pass(tenant)
        await _pass(tenant, 30)

        assert await _actions(db, routine.id) == []
        assert (await _fresh(db, routine)).is_active is True
        assert await _warnings(db, tenant.owner.user_id) == []


class TestRoutine:
    async def test_warned_once_when_the_suggestion_appears_and_paused_a_week_later(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)

        await _pass(tenant)
        await _pass(tenant)
        await _pass(tenant, 6)

        [action] = await _actions(db, routine.id)
        assert action.due_at == NOW + WEEK
        assert action.params == {"days": 200, "threshold": 30}
        assert action.done_at is None
        [warning] = await _warnings(db, tenant.owner.user_id)
        assert "Daily digest" in warning.summary
        assert warning.summary.endswith("Keep it to stop this; Remind me later doesn't.")
        assert (warning.render_context or {})["due_on"] == (NOW + WEEK).date().isoformat()
        assert (await _fresh(db, routine)).is_active is True
        read_at = NOW + timedelta(days=1)
        warning.read_at = read_at
        await db.flush()

        await _pass(tenant, 7)

        paused = await _fresh(db, routine)
        assert paused.is_active is False
        assert paused.archived_at is None
        await db.refresh(action)
        assert action.done_at == paused.paused_at
        assert action.closed_at is None
        await db.refresh(warning)
        assert (warning.render_context or {})["resolved"] == "done"
        assert warning.read_at == read_at
        [done] = await _warnings(db, tenant.owner.user_id, "housekeeping_pause_done")
        assert done.summary.startswith("Housekeeping paused the routine 'Daily digest'")
        assert (done.render_context or {})["resource_name"] == "Daily digest"
        [audit] = await _audits(db, routine.id)
        assert audit.actor_user_id is None
        assert audit.details == {
            "rule": "routine_unread",
            "resource_type": "routine",
            "resource_id": str(routine.id),
            "days": 207,
            "threshold": 30,
            "sources": [],
        }

    async def test_a_pass_that_runs_late_still_gives_a_full_week(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)

        await _pass(tenant, late=3)
        await _pass(tenant, 7)

        [action] = await _actions(db, routine.id)
        assert action.warned_at == NOW + timedelta(days=3)
        assert action.due_at == NOW + timedelta(days=10)
        assert (await _fresh(db, routine)).is_active is True

        await _pass(tenant, 10)

        assert (await _fresh(db, routine)).is_active is False

    async def test_a_pause_in_effect_stays_open_and_resuming_restarts_the_clock(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        await _pass(tenant, 7)
        await _pass(tenant, 8)
        [action] = await _actions(db, routine.id)
        assert action.closed_at is None

        routine.is_active = True
        await db.flush()
        await _pass(tenant, 9)
        await _pass(tenant, 38)

        [closed] = await _actions(db, routine.id)
        assert closed.closed_reason == "resumed"
        assert closed.closed_at == NOW + timedelta(days=9)

        await _pass(tenant, 39)

        assert len(await _actions(db, routine.id)) == 2

    async def test_paused_again_by_hand_the_pause_is_no_longer_housekeepings(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        await _pass(tenant, 7)
        await db.execute(
            update(AgentTrigger)
            .where(AgentTrigger.id == routine.id)
            .values(paused_at=NOW + timedelta(days=8))
        )

        await _pass(tenant, 9)

        [action] = await _actions(db, routine.id)
        assert action.closed_reason == "resumed"

    async def test_archived_after_the_pause_it_is_gone(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        await _pass(tenant, 7)
        routine.archived_at = NOW + timedelta(days=8)
        await db.flush()

        await _pass(tenant, 9)

        [action] = await _actions(db, routine.id)
        assert action.closed_reason == "gone"

    async def test_a_watch_is_never_paused(self, db: AsyncSession, tenant: Tenant) -> None:
        watch = await tenant.watch(tenant.owner, is_active=True, created_at=_days_ago(200))
        await _switch(tenant)

        await _pass(tenant)
        await _pass(tenant, 7)

        assert await _actions(db, watch.id) == []
        await db.refresh(watch)
        assert watch.is_active is True

    async def test_a_routine_waiting_behind_its_agents_suggestion_is_skipped(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        draft = await tenant.agent(created_days=90)
        routine = await _unread(tenant, draft)
        await _switch(tenant)

        await _pass(tenant)
        await _pass(tenant, 7)

        assert await _actions(db, routine.id) == []
        assert (await _fresh(db, routine)).is_active is True

    async def test_a_creator_who_left_is_replaced_by_the_owners_and_admins(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        admin = await tenant.person("admin")
        routine = await tenant.routine(
            await tenant.agent(published=True),
            creator=member,
            is_active=True,
            created_at=_days_ago(200),
        )
        await _switch(tenant)
        await db.execute(
            delete(OrganizationMember).where(OrganizationMember.user_id == member.user_id)
        )

        await _pass(tenant)

        assert len(await _actions(db, routine.id)) == 1
        assert await _warnings(db, member.user_id) == []
        assert len(await _warnings(db, tenant.owner.user_id)) == 1
        assert len(await _warnings(db, admin.user_id)) == 1

    async def test_a_creator_who_may_no_longer_run_the_agent_is_not_warned(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(published=True)
        routine = await tenant.routine(
            agent, creator=member, is_active=True, created_at=_days_ago(200)
        )
        agent.visibility = "private"
        await db.flush()
        await _switch(tenant)

        await _pass(tenant)

        assert len(await _actions(db, routine.id)) == 1
        assert await _warnings(db, member.user_id) == []
        assert len(await _warnings(db, tenant.owner.user_id)) == 1

    async def test_the_warning_is_hidden_once_its_reader_may_no_longer_act_on_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(published=True)
        await tenant.routine(agent, creator=member, is_active=True, created_at=_days_ago(200))
        await _switch(tenant)
        await _pass(tenant)
        [warning] = await _warnings(db, member.user_id)
        center = NotificationCenterService(db)
        assert (await center.gate_for(member, warning)).visible is True

        agent.visibility = "private"
        await db.flush()

        assert (await center.gate_for(member, warning)).visible is False
        assert (await center.gate_for(tenant.owner, warning)).visible is True
        warning.render_context = {**(warning.render_context or {}), "resource_id": "unknown"}
        assert (await center.gate_for(tenant.owner, warning)).visible is False

    async def test_an_unnamed_routine_is_named_after_its_agent(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        await tenant.routine(agent, is_active=True, created_at=_days_ago(200), name=None)
        await _switch(tenant)

        await _pass(tenant)

        [warning] = await _warnings(db, tenant.owner.user_id)
        assert (warning.render_context or {})["resource_name"] == agent.name


async def _keep(tenant: Tenant, routine: AgentTrigger, _agent: Agent) -> None:
    await HousekeepingService(tenant.db).record_keep(
        tenant.owner,
        HousekeepingKeepCreate(
            resource_type="routine", resource_id=routine.id, reason="seasonal", duration="3m"
        ),
    )


def _keeping(routine: AgentTrigger) -> HousekeepingKeepCreate:
    return HousekeepingKeepCreate(
        resource_type="routine", resource_id=routine.id, reason="seasonal", duration="3m"
    )


async def _open_findings(db: AsyncSession, resource_id: uuid.UUID) -> list[HousekeepingFinding]:
    rows = await db.scalars(
        select(HousekeepingFinding).where(
            HousekeepingFinding.resource_id == resource_id,
            HousekeepingFinding.closed_at.is_(None),
        )
    )
    return list(rows.all())


async def _read_now(tenant: Tenant, routine: AgentTrigger, _agent: Agent) -> None:
    await _read(tenant.db, tenant, "routine", routine.id, NOW + timedelta(days=3))


async def _pause_by_hand(tenant: Tenant, routine: AgentTrigger, _agent: Agent) -> None:
    routine.is_active = False
    await tenant.db.flush()


async def _archive(tenant: Tenant, routine: AgentTrigger, _agent: Agent) -> None:
    routine.is_active = False
    routine.archived_at = NOW
    await tenant.db.flush()


async def _delete(tenant: Tenant, routine: AgentTrigger, _agent: Agent) -> None:
    await tenant.db.delete(routine)
    await tenant.db.flush()


async def _policy_off(tenant: Tenant, _routine: AgentTrigger, _agent: Agent) -> None:
    await _switch(tenant, on=False)


async def _rule_off(tenant: Tenant, _routine: AgentTrigger, _agent: Agent) -> None:
    await _switch(tenant, routine_unread={"enabled": False})


async def _agent_flagged(tenant: Tenant, _routine: AgentTrigger, agent: Agent) -> None:
    agent.current_version_id = None
    agent.created_at = _days_ago(90)
    await tenant.db.flush()


class TestCancelled:
    @pytest.mark.parametrize(
        ("change", "reason"),
        [
            (_keep, "kept"),
            (_read_now, "used"),
            (_pause_by_hand, "paused"),
            (_archive, "gone"),
            (_delete, "gone"),
            (_policy_off, "policy_off"),
            (_rule_off, "policy_off"),
            (_agent_flagged, "waiting"),
        ],
    )
    async def test_a_suggestion_that_goes_away_cancels_the_pause_with_its_reason(
        self,
        db: AsyncSession,
        tenant: Tenant,
        change: Callable[[Tenant, AgentTrigger, Agent], Awaitable[None]],
        reason: str,
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _unread(tenant, agent)
        routine_id = routine.id
        await _switch(tenant)
        await _pass(tenant)

        await change(tenant, routine, agent)
        await _pass(tenant, 7)

        [action] = await _actions(db, routine_id)
        assert action.closed_reason == reason
        assert action.done_at is None
        assert await _audits(db, routine_id) == []
        [note] = await _warnings(db, tenant.owner.user_id, "housekeeping_pause_called_off")
        assert (note.render_context or {})["reason"] == reason
        assert note.summary == "Housekeeping will no longer pause the routine 'Daily digest'."


class TestCalledOffAtOnce:
    async def test_the_suggestion_carries_its_planned_pause(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)

        [action] = await _actions(db, routine.id)
        [finding] = (
            await HousekeepingService(db).findings(tenant.owner, resource_type="routine")
        ).items
        assert finding.planned_action is not None
        assert finding.planned_action.kind == "pause"
        assert finding.planned_action.due_at == action.due_at

    async def test_keeping_it_takes_the_planned_pause_off_the_list(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _unread(tenant, agent)
        await _switch(tenant)
        await _pass(tenant)
        service = HousekeepingService(db)
        assert [
            item.resource_id for item in (await service.planned_actions(tenant.owner)).items
        ] == [routine.id]

        await _keep(tenant, routine, agent)

        assert (await service.planned_actions(tenant.owner)).items == []
        [action] = await _actions(db, routine.id)
        assert action.closed_reason == "kept"

    async def test_stopping_a_keep_brings_back_the_suggestion_and_its_pause(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        service = HousekeepingService(db)
        [finding] = await _open_findings(db, routine.id)
        [planned] = await _actions(db, routine.id)
        first_seen, due = finding.first_seen_at, planned.due_at

        keep = await service.record_keep(tenant.owner, _keeping(routine))
        assert await _open_findings(db, routine.id) == []
        other = await _unread(tenant)
        await service.record_keep(tenant.owner, _keeping(other))
        returns = {
            each.resource_id: each.pause_returns_on
            for each in (await service.keeps(tenant.owner, resource_type="routine")).items
        }
        assert returns == {routine.id: due, other.id: None}
        await service.revoke_keep(tenant.owner, keep.id)

        [back] = await _open_findings(db, routine.id)
        assert (back.id, back.first_seen_at) == (finding.id, first_seen)
        [action] = await _actions(db, routine.id)
        assert (action.closed_at, action.closed_reason, action.due_at) == (None, None, due)
        assert [
            item.resource_id for item in (await service.planned_actions(tenant.owner)).items
        ] == [routine.id]
        history = await service.history(
            tenant.owner, resource_type="routine", resource_id=routine.id
        )
        replanned = [item for item in history.items if item.kind == "pause_replanned"]
        assert [(item.reason, item.params) for item in replanned] == [
            ("pause_planned", {"due_at": due.isoformat()})
        ]
        [warning] = await _warnings(db, tenant.owner.user_id)
        assert "resolved" not in (warning.render_context or {})
        [note] = await _warnings(db, tenant.owner.user_id, "housekeeping_pause_called_off")
        assert note.dismissed_at is not None

        await service.record_keep(tenant.owner, _keeping(routine))
        notes = await _warnings(db, tenant.owner.user_id, "housekeeping_pause_called_off")
        assert [note.dismissed_at is None for note in notes] == [False, True]

    async def test_listing_keeps_costs_the_same_queries_however_many_bring_a_pause_back(
        self, db: AsyncSession, tenant: Tenant, engine: AsyncEngine
    ) -> None:
        routines = [await _unread(tenant) for _ in range(4)]
        await _switch(tenant)
        await _pass(tenant)
        service = HousekeepingService(db)
        statements: list[str] = []

        def record(*event: object) -> None:
            statements.append(str(event[2]))

        async def listed() -> tuple[int, list[bool]]:
            statements.clear()
            sa_event.listen(engine.sync_engine, "before_cursor_execute", record)
            try:
                keeps = (await service.keeps(tenant.owner, resource_type="routine")).items
            finally:
                sa_event.remove(engine.sync_engine, "before_cursor_execute", record)
            return len(statements), [each.pause_returns_on is not None for each in keeps]

        await service.record_keep(tenant.owner, _keeping(routines[0]))
        few, _ = await listed()
        for routine in routines[1:]:
            await service.record_keep(tenant.owner, _keeping(routine))
        many, returning = await listed()

        assert returning == [True] * 4
        assert many == few

    @pytest.mark.parametrize(
        "switched_off", [{"auto_pause": {"enabled": False}}, {"enabled": False}]
    )
    async def test_a_pause_the_settings_stopped_allowing_while_kept_is_not_brought_back(
        self, db: AsyncSession, tenant: Tenant, switched_off: dict[str, object]
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        service = HousekeepingService(db)
        keep = await service.record_keep(tenant.owner, _keeping(routine))
        await service.update_settings(
            tenant.owner, HousekeepingSettingsUpdate.model_validate(switched_off)
        )

        kept = (await service.keeps(tenant.owner, resource_type="routine")).items
        assert [each.pause_returns_on for each in kept] == [None] * len(kept)

        await service.revoke_keep(tenant.owner, keep.id)

        [action] = await _actions(db, routine.id)
        assert action.closed_reason == "kept"
        assert (await service.planned_actions(tenant.owner)).items == []

    async def test_a_pause_whose_day_passed_while_kept_is_not_brought_back(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        service = HousekeepingService(db)
        keep = await service.record_keep(tenant.owner, _keeping(routine))
        [action] = await _actions(db, routine.id)
        action.due_at = _days_ago(1)
        await db.flush()

        await service.revoke_keep(tenant.owner, keep.id)

        assert len(await _open_findings(db, routine.id)) == 1
        [action] = await _actions(db, routine.id)
        assert action.closed_reason == "kept"

    async def test_what_the_rule_raised_again_since_is_not_raised_twice(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        service = HousekeepingService(db)
        keep = await service.record_keep(tenant.owner, _keeping(routine))
        keep.expires_at = NOW + timedelta(hours=1)
        await db.flush()
        await _pass(tenant, 1)

        await service.revoke_keep(tenant.owner, keep.id)

        assert len(await _open_findings(db, routine.id)) == 1
        assert [action.closed_at is None for action in await _actions(db, routine.id)] == [
            False,
            True,
        ]

    async def test_pausing_the_routine_by_hand_calls_off_its_planned_pause(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        service = HousekeepingService(db)

        routine.is_active = False
        await db.flush()
        await service.reconsider(
            tenant.org.id,
            resource_type="routine",
            resource_id=routine.id,
            actor_user_id=None,
            change=None,
        )

        [action] = await _actions(db, routine.id)
        assert action.closed_reason == "paused"
        assert action.done_at is None
        assert (await service.planned_actions(tenant.owner)).items == []

    async def test_a_routine_switched_off_elsewhere_announces_no_pause(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        service = HousekeepingService(db)

        routine.is_active = False
        await db.flush()

        assert (await service.planned_actions(tenant.owner)).items == []

    async def test_a_base_whose_syncs_are_paused_by_hand_is_never_paused_again(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        source = await _source(tenant, base)
        await _switch(tenant)
        await _pass(tenant)

        source.is_active = False
        await db.flush()
        await HousekeepingService(db).reconsider(
            tenant.org.id,
            resource_type="knowledge_base",
            resource_id=base.id,
            actor_user_id=None,
            change=None,
        )
        await _pass(tenant, 7)

        [action] = await _actions(db, base.id)
        assert (action.closed_reason, action.done_at) == ("paused", None)
        assert await _audits(db, base.id) == []

    async def test_a_base_still_syncing_from_another_source_keeps_its_planned_pause(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        first = await _source(tenant, base)
        await _source(tenant, base)
        await _switch(tenant)
        await _pass(tenant)

        first.is_active = False
        await db.flush()
        await HousekeepingService(db).reconsider(
            tenant.org.id,
            resource_type="knowledge_base",
            resource_id=base.id,
            actor_user_id=None,
            change=None,
        )

        [action] = await _actions(db, base.id)
        assert (action.closed_at, action.done_at) == (None, None)

    async def test_resumed_after_a_hand_pause_it_is_warned_about_again(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        routine.is_active = False
        await db.flush()
        await HousekeepingService(db).reconsider(
            tenant.org.id,
            resource_type="routine",
            resource_id=routine.id,
            actor_user_id=None,
            change=None,
        )

        routine.is_active = True
        await db.flush()
        await _pass(tenant, 2)

        closed, planned = await _actions(db, routine.id)
        assert closed.closed_reason == "paused"
        assert planned.closed_at is None
        assert planned.due_at == NOW + timedelta(days=2) + WEEK
        warnings = {
            warning.occurrence_id: warning for warning in await _warnings(db, tenant.owner.user_id)
        }
        first = warnings[f"housekeeping_pause:{closed.id}"]
        again = warnings[f"housekeeping_pause:{planned.id}"]
        assert (first.render_context or {})["resolved"] == "called_off"
        assert first.read_at is not None
        assert "resolved" not in (again.render_context or {})
        [note] = await _warnings(db, tenant.owner.user_id, "housekeeping_pause_called_off")
        assert (note.render_context or {})["reason"] == "paused"
        assert note.dismissed_at is None

    async def test_switching_the_policy_off_calls_off_what_is_not_paused_yet(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        paused = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        await _pass(tenant, 7)
        planned = await _unread(tenant)
        await _pass(tenant, 8)

        await _switch(tenant, on=False)

        [still] = (await HousekeepingService(db).planned_actions(tenant.owner)).items
        assert still.resource_id == paused.id
        assert still.done_at is not None
        [action] = await _actions(db, planned.id)
        assert action.closed_reason == "policy_off"
        [note] = await _warnings(db, tenant.owner.user_id, "housekeeping_pause_called_off")
        assert (note.render_context or {})["resource_id"] == str(planned.id)
        assert (note.render_context or {})["reason"] == "policy_off"

    async def test_nobody_warned_is_told_nothing_when_a_pause_is_called_off(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        await db.execute(delete(Notification))

        await _keep(tenant, routine, await tenant.agent(published=True))

        assert await db.scalar(select(Notification)) is None

    async def test_switching_one_type_off_leaves_the_other_planned(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        base = await _base(tenant)
        await _source(tenant, base)
        await _switch(tenant)
        await _pass(tenant)

        await _switch(tenant, routine_unread={"enabled": False})

        [left] = (await HousekeepingService(db).planned_actions(tenant.owner)).items
        assert left.resource_id == base.id
        assert left.done_at is None
        [action] = await _actions(db, routine.id)
        assert action.closed_reason == "policy_off"

    @pytest.mark.parametrize(
        "stored",
        [
            {"auto_pause": {"enabled": False}},
            {"auto_pause": {"enabled": True}, "routine_unread": {"enabled": False}},
        ],
    )
    async def test_settings_written_past_the_service_still_stop_the_pause(
        self, db: AsyncSession, tenant: Tenant, stored: dict[str, JsonValue]
    ) -> None:
        """The nightly pass reads the settings itself, so the opt-in holds whatever wrote them."""
        routine = await _unread(tenant)
        await _switch(tenant)
        await _pass(tenant)
        await organization_repo.set_housekeeping_settings(db, tenant.org, settings=stored)

        await _pass(tenant, 7)

        [action] = await _actions(db, routine.id)
        assert action.closed_reason == "policy_off"
        assert (await _fresh(db, routine)).is_active is True


class TestKnowledgeBase:
    async def test_a_personal_base_is_never_paused(self, db: AsyncSession, tenant: Tenant) -> None:
        base = await _base(tenant, scope="personal")
        source = await _source(tenant, base)
        await _switch(tenant)

        await _pass(tenant)
        await _pass(tenant, 7)

        suggested = await db.scalar(
            select(HousekeepingFinding).where(
                HousekeepingFinding.resource_id == base.id, HousekeepingFinding.closed_at.is_(None)
            )
        )
        assert suggested is not None
        assert await _actions(db, base.id) == []
        assert await _warnings(db, tenant.owner.user_id) == []
        assert (await _fresh(db, source)).is_active is True

    async def test_every_scheduled_source_is_paused_and_the_base_left_alone(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        first, second = await _source(tenant, base), await _source(tenant, base)
        by_hand = await _source(tenant, base, schedule=None)
        await _switch(tenant)

        await _pass(tenant)
        [warning] = await _warnings(db, tenant.owner.user_id)
        assert base.name in warning.summary
        await _pass(tenant, 7)

        for source in (first, second):
            assert (await _fresh(db, source)).is_active is False
        assert (await _fresh(db, by_hand)).is_active is True
        assert (await _fresh(db, base)).archived_at is None
        [action] = await _actions(db, base.id)
        assert action.done_at == first.paused_at
        assert action.params["sources"] in (
            [str(first.id), str(second.id)],
            [str(second.id), str(first.id)],
        )
        [audit] = await _audits(db, base.id)
        assert audit.actor_user_id is None
        assert (audit.details or {})["sources"] == action.params["sources"]

    async def test_in_effect_while_any_source_it_paused_stays_paused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        first, second = await _source(tenant, base), await _source(tenant, base)
        await _switch(tenant)
        await _pass(tenant)
        await _pass(tenant, 7)

        first.is_active = True
        await db.flush()
        await _pass(tenant, 8)
        [action] = await _actions(db, base.id)
        assert action.closed_at is None

        second.is_active = True
        await db.flush()
        await _pass(tenant, 9)
        await db.refresh(action)
        assert action.closed_reason == "resumed"

    async def test_searched_before_the_day_it_is_not_paused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        source = await _source(tenant, base)
        await _switch(tenant)
        await _pass(tenant)

        await _searched_at(tenant, base, NOW + timedelta(days=2))
        await _pass(tenant, 7)

        [action] = await _actions(db, base.id)
        assert action.closed_reason == "used"
        assert (await _fresh(db, source)).is_active is True

    async def test_a_base_whose_syncs_stopped_is_not_paused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        source = await _source(tenant, base)
        await _switch(tenant)
        await _pass(tenant)

        source.is_active = False
        await db.flush()
        await _pass(tenant, 7)

        [action] = await _actions(db, base.id)
        assert action.closed_reason == "paused"

    async def test_archived_after_the_pause_it_is_gone(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        await _source(tenant, base)
        await _switch(tenant)
        await _pass(tenant)
        await _pass(tenant, 7)
        base.archived_at = NOW + timedelta(days=8)
        await db.flush()

        await _pass(tenant, 9)

        [action] = await _actions(db, base.id)
        assert action.closed_reason == "gone"


class TestNothingElse:
    async def test_no_policy_path_archives_deletes_or_touches_a_key(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _unread(tenant, agent)
        base = await _base(tenant)
        await _source(tenant, base)
        key = ApiKey(
            organization_id=tenant.org.id,
            user_id=tenant.owner.user_id,
            name="ci",
            prefix=uuid.uuid4().hex[:12],
            key_hash=uuid.uuid4().hex,
            scopes=["agents:run"],
        )
        db.add(key)
        await db.flush()
        await _switch(tenant)

        async def counts() -> list[int]:
            return [
                await db.scalar(select(func.count()).select_from(model)) or 0
                for model in (AgentTrigger, KnowledgeBase, SyncSource, Agent, ApiKey)
            ]

        before = await counts()
        for days in (0, 7, 8, 30, 60):
            await _pass(tenant, days)

        assert await counts() == before
        for row in (routine, base, agent):
            await db.refresh(row)
            assert row.archived_at is None
        await db.refresh(key)
        assert key.revoked_at is None
        assert key.expires_at is None


class TestScope:
    async def test_another_organizations_routines_are_never_planned(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        foreign = await _unread(other)
        await _switch(tenant)
        await _unread(tenant)

        await _pass(tenant)
        await _pass(tenant, 7)
        await HousekeepingService(db).compute(other.org.id, now=NOW + WEEK, clock=NOW + WEEK)

        assert await _actions(db, foreign.id) == []
        assert (await _fresh(db, foreign)).is_active is True

    async def test_the_list_shows_only_what_the_caller_may_act_on(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await _unread(tenant)
        base = await _base(tenant)
        source = await _source(tenant, base)
        viewer = await tenant.person("viewer")
        await _switch(tenant)
        await _pass(tenant)
        await _pass(tenant, 7)
        service = HousekeepingService(db)

        everything = await service.planned_actions(tenant.owner)
        routines = await service.planned_actions(tenant.owner, resource_type="routine")

        assert {item.resource_id for item in everything.items} == {routine.id, base.id}
        [only] = routines.items
        assert only.resource_id == routine.id
        assert only.source_ids == []
        [kb] = [item for item in everything.items if item.resource_id == base.id]
        assert kb.source_ids == [source.id]
        assert kb.done_at is not None
        assert (await service.planned_actions(viewer)).items == []
