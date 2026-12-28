"""Archiving an agent stops what runs for it, and its restore offers to turn each thing back on.

An archived agent refuses every run, so whatever starts it by itself is turned off
rather than left to be refused on every fire: its routines and watches are
archived (provider webhooks taken down), its eval suites paused, its channel
bindings and embeds switched off, and its planned tasks cancelled. Only what was
on is touched, and each item is recorded (`agent_archive_stops`). Restoring the
agent brings its routines and watches back paused; the rest stays off until
somebody turns it on from the agent's page, through that item's own checks. A
cancelled task is not turned on there: it is scheduled again from its board.

Example:
    ```python
    impact = await AgentArchiveService(db).impact(ctx, agent_id)
    await AgentRegistryService(db).archive(ctx, agent_id)  # runs `cascade`
    ```
"""

import logging
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import DeferredAudit, record_audit
from app.core.exceptions import AppException, BadRequestError
from app.core.permissions import AuthContext, Perm
from app.db.models.agent import Agent, AgentStatus
from app.db.models.agent_embed import AgentEmbed
from app.db.models.agent_exposure import AgentExposure
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.eval_suite import EvalSuite
from app.db.models.task_board import TaskBoard
from app.db.models.watch import Watch
from app.repositories import (
    agent_archive_stop_repo,
    agent_embed_repo,
    agent_exposure_repo,
    agent_trigger_repo,
    eval_suite_repo,
    user_repo,
    watch_repo,
)
from app.repositories import task as task_repo
from app.schemas.agent_archive import (
    ArchiveDelegator,
    ArchiveImpact,
    ArchiveItem,
    ArchiveStopBlock,
    ArchiveStopEnable,
    ArchiveStopEnableResult,
    ArchiveStopKind,
    ArchiveStopList,
    ArchiveStopOutcome,
    ArchiveStopRead,
)
from app.services.access import AGENT, resolve_access
from app.services.personal_policy import in_person_for
from app.services.task_columns import from_cells

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Task:
    """A task on a board that this agent was to work on, through its one-shot routine.

    `is_active` reads as it does on the other kinds: true while the task is still
    to run (planned), false once the archive cancelled it.
    """

    id: UUID
    title: str
    table_id: UUID
    board: TaskBoard
    trigger: AgentTrigger | None
    is_active: bool


type Dependant = AgentTrigger | Watch | EvalSuite | AgentExposure | AgentEmbed | _Task

_KINDS: tuple[ArchiveStopKind, ...] = (
    "routine",
    "watch",
    "eval_suite",
    "exposure",
    "embed",
    "task",
)


@dataclass(frozen=True)
class _Item:
    kind: ArchiveStopKind
    row: Dependant
    name: str


def _name(kind: ArchiveStopKind, row: Dependant, agent: Agent) -> str:
    if isinstance(row, _Task):
        return row.title
    if isinstance(row, AgentTrigger):
        return row.name or agent.name
    if isinstance(row, Watch):
        return row.title
    if isinstance(row, AgentExposure):
        return row.surface.capitalize()
    if isinstance(row, EvalSuite | AgentEmbed):
        return row.name
    raise AssertionError(kind)  # pragma: no cover - `_KINDS` is closed


def _table(item: _Item) -> UUID | None:
    return item.row.table_id if isinstance(item.row, _Task) else None


def _is_on(row: Dependant) -> bool:
    return bool(row.is_active)


def _mine(ctx: AuthContext, item: _Item) -> bool:
    """Whether the viewer may see this item by name: a watch is its owner's alone.

    A key without `personal:consent` acts for its issuer without being them in
    person, so their watches are counted, never named, through it.
    """
    if not isinstance(item.row, Watch):
        return True
    return item.row.user_id == ctx.user_id and in_person_for(ctx)


class AgentArchiveService:
    """What an agent's archive turns off, and turning it back on after a restore."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def impact(self, ctx: AuthContext, agent_id: UUID) -> ArchiveImpact:
        """What archiving this agent would turn off now, for the confirmation to list.

        Needs what archiving needs, `agents:edit`; anybody else gets "not found".
        """
        from app.services.agent_registry import AgentRegistryService

        agent = await self._agent(ctx, agent_id)
        items = await self._on(ctx, agent)
        counts: dict[ArchiveStopKind, int] = dict.fromkeys(_KINDS, 0)
        for item in items:
            counts[item.kind] += 1
        unseen = await self._unseen_tasks(ctx, items)
        delegators, hidden_delegators = await AgentRegistryService(self.db).delegators_of(
            ctx, agent
        )
        return ArchiveImpact(
            counts=counts,
            items=[
                ArchiveItem(kind=item.kind, id=item.row.id, name=item.name, table_id=_table(item))
                for item in items
                if _mine(ctx, item) and item.row.id not in unseen
            ],
            others_watches=sum(1 for item in items if not _mine(ctx, item)),
            hidden_tasks=len(unseen),
            delegators=[ArchiveDelegator(id=row.id, name=row.name) for row in delegators],
            hidden_delegators=hidden_delegators,
        )

    async def cascade(self, ctx: AuthContext, agent: Agent) -> dict[ArchiveStopKind, int]:
        """Turn off everything that runs for this agent, record each, and tell the people affected.

        Called by `AgentRegistryService.archive` in its own transaction, after its
        refusals, so a refused archive turns nothing off. Every notice - the ones it
        sends and the pauses a routine's reconsider calls off - goes out before the
        first audit entry: a notice key-shares its recipient's user row, and the audit
        chain lock is held to the end of the transaction.

        Returns:
            How many of each kind was turned off, for the archive's audit entry.
        """
        from app.services.agent_trigger import AgentTriggerService
        from app.services.eval_suite import EvalSuiteService
        from app.services.notifications import NotificationService
        from app.services.watches import WatchService

        items = await self._on(ctx, agent, lock=True)
        notices = NotificationService(self.db)
        entries: list[DeferredAudit] = []
        for item in items:
            row = item.row
            if isinstance(row, AgentTrigger):
                entries.append(await AgentTriggerService(self.db).archive_with_agent(ctx, row))
                await notices.routine_moved_with_agent(
                    organization_id=agent.organization_id,
                    owner_user_id=row.created_by_user_id,
                    actor_user_id=ctx.subject_id,
                    routine_id=row.id,
                    routine_kind="trigger",
                    routine_name=row.name,
                    agent=agent,
                    restored=False,
                )
            elif isinstance(row, Watch):
                entries.append(await WatchService(self.db).archive_with_agent(ctx, row))
                await notices.routine_moved_with_agent(
                    organization_id=agent.organization_id,
                    owner_user_id=row.user_id,
                    actor_user_id=ctx.subject_id,
                    routine_id=row.id,
                    routine_kind="watch",
                    routine_name=row.title,
                    agent=agent,
                    restored=False,
                )
            elif isinstance(row, EvalSuite):
                entries.append(await EvalSuiteService(self.db).pause_with_agent(row))
            elif isinstance(row, AgentExposure):
                await agent_exposure_repo.update(
                    self.db, exposure=row, update_data={"is_active": False}
                )
                entries.append(
                    self._switched_off(
                        ctx,
                        agent,
                        "agent.exposure_paused",
                        {"exposure_id": str(row.id), "changes": {"is_active": False}},
                    )
                )
            elif isinstance(row, _Task):
                assert row.trigger is not None
                entries.append(
                    await AgentTriggerService(self.db).cancel_task_with_agent(row.trigger)
                )
            else:
                await agent_embed_repo.update(
                    self.db, db_embed=row, update_data={"is_active": False}
                )
                entries.append(
                    self._switched_off(
                        ctx,
                        agent,
                        "agent.embed_updated",
                        {"embed_id": str(row.id), "fields": ["is_active"]},
                    )
                )
        await agent_archive_stop_repo.record(
            self.db,
            organization_id=agent.organization_id,
            agent_id=agent.id,
            items=[(item.kind, item.row.id) for item in items],
        )
        for entry in entries:
            await entry()
        counts: dict[ArchiveStopKind, int] = {}
        for item in items:
            counts[item.kind] = counts.get(item.kind, 0) + 1
        return counts

    def _switched_off(
        self, ctx: AuthContext, agent: Agent, action: str, details: dict[str, JsonValue]
    ) -> DeferredAudit:
        async def record() -> None:
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=agent.organization_id,
                action=action,
                target_type="agent",
                target_id=str(agent.id),
                details=details | {"reason": "agent_archived"},
            )

        return record

    async def restore(self, ctx: AuthContext, agent: Agent) -> None:
        """Bring back paused the routines and watches the archive took; the rest stays off.

        A watch whose person already has as many as allowed stays archived, and the
        agent's page says why. Each item audits as it comes back and its person is told
        after, so the people who may be told are locked first: a notice key-shares its
        recipient's user row, and the audit chain lock is held to the end of the
        transaction.
        """
        from app.services.agent_trigger import AgentTriggerService
        from app.services.notifications import NotificationService
        from app.services.watches import WatchService

        archived: list[AgentTrigger | Watch] = []
        for stop in await agent_archive_stop_repo.list_for_agent(
            self.db, organization_id=agent.organization_id, agent_id=agent.id
        ):
            if stop.kind == "routine":
                trigger = await agent_trigger_repo.get(
                    self.db, stop.item_id, organization_id=agent.organization_id
                )
                if trigger is not None and trigger.archived_at is not None:
                    archived.append(trigger)
            elif stop.kind == "watch":
                watch = await watch_repo.get_by_id(self.db, stop.item_id)
                if (
                    watch is not None
                    and watch.organization_id == agent.organization_id
                    and watch.archived_at is not None
                ):
                    archived.append(watch)
        await user_repo.hold_key_share(
            self.db,
            [
                owner
                for row in archived
                if (owner := row.user_id if isinstance(row, Watch) else row.created_by_user_id)
                is not None
            ],
        )
        notices = NotificationService(self.db)
        for row in archived:
            if isinstance(row, AgentTrigger):
                await AgentTriggerService(self.db).unarchive(ctx, agent.id, row.id)
                await notices.routine_moved_with_agent(
                    organization_id=agent.organization_id,
                    owner_user_id=row.created_by_user_id,
                    actor_user_id=ctx.subject_id,
                    routine_id=row.id,
                    routine_kind="trigger",
                    routine_name=row.name,
                    agent=agent,
                    restored=True,
                )
            elif await WatchService(self.db).restore_with_agent(ctx, row):
                await notices.routine_moved_with_agent(
                    organization_id=agent.organization_id,
                    owner_user_id=row.user_id,
                    actor_user_id=ctx.subject_id,
                    routine_id=row.id,
                    routine_kind="watch",
                    routine_name=row.title,
                    agent=agent,
                    restored=True,
                )

    async def stops(self, ctx: AuthContext, agent_id: UUID) -> ArchiveStopList:
        """What the archive turned off and is still off, each with whether this caller may turn it on.

        A record whose item is on again, by the card or anywhere else, or gone, is
        dropped here rather than shown.
        """
        agent = await self._agent(ctx, agent_id)
        live, stale = await self._stopped(agent)
        await agent_archive_stop_repo.forget(
            self.db, organization_id=agent.organization_id, ids=stale
        )
        publish = await resolve_access(
            self.db, ctx, agent, Perm.AGENTS_PUBLISH, resource_type=AGENT
        )
        at_limit = await self._at_watch_limit(ctx, live)
        unseen = await self._unseen_tasks(ctx, [item for _, item in live])
        items = []
        others_watches = 0
        for _, item in live:
            if not _mine(ctx, item):
                others_watches += 1
                continue
            if item.row.id in unseen:
                continue
            blocked = self._blocked(ctx, item, publish=publish, at_limit=at_limit)
            items.append(
                ArchiveStopRead(
                    kind=item.kind,
                    id=item.row.id,
                    name=item.name,
                    table_id=_table(item),
                    can_enable=blocked is None,
                    blocked=blocked,
                )
            )
        return ArchiveStopList(
            items=items,
            total=len(items),
            others_watches=others_watches,
            hidden_tasks=len(unseen),
        )

    async def enable(
        self, ctx: AuthContext, agent_id: UUID, data: ArchiveStopEnable
    ) -> ArchiveStopEnableResult:
        """Turn on what the archive turned off, each through its own path and its own checks.

        Every item answers for itself: one the caller may not turn on, or that its
        own path refuses (a routine whose sources need review), is reported and the
        rest go ahead.

        Raises:
            BadRequestError: The agent is still archived; restore it first.
        """
        agent = await self._agent(ctx, agent_id)
        if agent.status == AgentStatus.ARCHIVED.value:
            raise BadRequestError(message="Restore the agent first", details={"agent_id": agent.id})
        live, stale = await self._stopped(agent)
        await agent_archive_stop_repo.forget(
            self.db, organization_id=agent.organization_id, ids=stale
        )
        wanted = None if data.ids is None else set(data.ids)
        publish = await resolve_access(
            self.db, ctx, agent, Perm.AGENTS_PUBLISH, resource_type=AGENT
        )
        at_limit = await self._at_watch_limit(ctx, live)
        outcomes: list[ArchiveStopOutcome] = []
        enabled: list[UUID] = []
        for stop_id, item in live:
            # Read before the savepoint: a refusal rolls it back and expires the row.
            item_id = item.row.id
            if not _mine(ctx, item) or (wanted is not None and item_id not in wanted):
                continue
            blocked = self._blocked(ctx, item, publish=publish, at_limit=at_limit)
            if blocked is not None:
                if wanted is not None:
                    outcomes.append(
                        ArchiveStopOutcome(
                            kind=item.kind, id=item_id, enabled=False, reason=blocked
                        )
                    )
                continue
            try:
                async with self.db.begin_nested():
                    await self._turn_on(ctx, agent, item)
            except AppException as refusal:
                outcomes.append(
                    ArchiveStopOutcome(
                        kind=item.kind, id=item_id, enabled=False, reason=refusal.message
                    )
                )
                continue
            enabled.append(stop_id)
            outcomes.append(ArchiveStopOutcome(kind=item.kind, id=item_id, enabled=True))
        await agent_archive_stop_repo.forget(
            self.db, organization_id=agent.organization_id, ids=enabled
        )
        return ArchiveStopEnableResult(items=outcomes)

    async def _turn_on(self, ctx: AuthContext, agent: Agent, item: _Item) -> None:
        from app.schemas.agent_embed import EmbedUpdate
        from app.schemas.agent_exposure import ExposureUpdate
        from app.schemas.agent_trigger import TriggerUpdate
        from app.schemas.eval_suite import EvalSuiteUpdate
        from app.schemas.watch import WatchUpdate
        from app.services.agent_embed import AgentEmbedService
        from app.services.agent_exposure import AgentExposureService
        from app.services.agent_trigger import AgentTriggerService
        from app.services.eval_suite import EvalSuiteService
        from app.services.watches import WatchService

        row = item.row
        if isinstance(row, AgentTrigger):
            await AgentTriggerService(self.db).update(
                ctx, agent.id, row.id, TriggerUpdate(is_active=True)
            )
        elif isinstance(row, Watch):
            watches = WatchService(self.db)
            if row.archived_at is not None:
                await watches.unarchive(ctx, row.id)
            await watches.update(ctx, row.id, WatchUpdate(is_active=True))
        elif isinstance(row, EvalSuite):
            await EvalSuiteService(self.db).update(
                ctx, agent.id, row.id, EvalSuiteUpdate(is_active=True)
            )
        elif isinstance(row, AgentExposure):
            await AgentExposureService(self.db).update(
                ctx, agent.id, row.id, ExposureUpdate(is_active=True)
            )
        else:
            await AgentEmbedService(self.db).update(ctx, row.id, EmbedUpdate(is_active=True))

    @staticmethod
    def _blocked(
        ctx: AuthContext, item: _Item, *, publish: bool, at_limit: bool
    ) -> ArchiveStopBlock | None:
        row = item.row
        if isinstance(row, _Task):
            return "task_cancelled"
        if isinstance(row, AgentTrigger):
            acts_for_someone_else = row.runs_as_creator and row.created_by_user_id != ctx.user_id
            return "creator_only" if acts_for_someone_else else None
        if isinstance(row, Watch):
            return "owner_at_limit" if row.archived_at is not None and at_limit else None
        if isinstance(row, AgentExposure | AgentEmbed):
            return None if publish else "not_permitted"
        return None

    async def _at_watch_limit(self, ctx: AuthContext, live: list[tuple[UUID, _Item]]) -> bool:
        """Whether the viewer has as many watches in use as allowed, asked only when one waits."""
        from app.services.watches import MAX_WATCHES

        waiting = any(
            isinstance(item.row, Watch) and item.row.archived_at is not None and _mine(ctx, item)
            for _, item in live
        )
        if not waiting or ctx.user_id is None:
            return False
        in_use = await watch_repo.list_own(
            self.db, organization_id=ctx.organization_id, user_id=ctx.user_id
        )
        return len(in_use) >= MAX_WATCHES

    async def _agent(self, ctx: AuthContext, agent_id: UUID) -> Agent:
        from app.services.agent_registry import AgentRegistryService

        return await AgentRegistryService(self.db).get(ctx, agent_id, perm=Perm.AGENTS_EDIT)

    async def _on(self, ctx: AuthContext, agent: Agent, *, lock: bool = False) -> list[_Item]:
        """Everything that runs for this agent and is on now.

        `lock` is the cascade's: each planned task's record is locked, and one a
        concurrent edit holds is passed over (see `_task`).
        """
        organization_id = agent.organization_id
        rows: list[tuple[ArchiveStopKind, Dependant]] = [
            *(
                ("routine", trigger)
                for trigger in await agent_trigger_repo.list_for_agent(
                    self.db, agent_id=agent.id, organization_id=organization_id
                )
                if trigger.one_shot is not True and trigger.archived_at is None
            ),
            *(
                ("watch", watch)
                for watch in await watch_repo.list_for_agent(
                    self.db, organization_id=organization_id, agent_id=agent.id
                )
                if watch.archived_at is None
            ),
            *(
                ("eval_suite", suite)
                for suite in await eval_suite_repo.list_for_agents(
                    self.db, [agent.id], organization_id=organization_id
                )
            ),
            *(
                ("exposure", exposure)
                for exposure in await agent_exposure_repo.list_for_agent(
                    self.db, agent_id=agent.id, organization_id=organization_id
                )
            ),
            *(
                ("embed", embed)
                for embed in await agent_embed_repo.list_for_agent(
                    self.db, agent_id=agent.id, organization_id=organization_id
                )
            ),
            *(("task", task) for task in await self._planned_tasks(agent, lock=lock)),
        ]
        return [
            _Item(kind=kind, row=row, name=_name(kind, row, agent))
            for kind, row in rows
            if _is_on(row)
        ]

    async def _stopped(self, agent: Agent) -> tuple[list[tuple[UUID, _Item]], list[UUID]]:
        """The recorded items still off, and the records whose item is on again or gone."""
        organization_id = agent.organization_id
        found: dict[tuple[str, UUID], Dependant] = {}
        for kind, row in [
            *(
                ("routine", row)
                for row in await agent_trigger_repo.list_for_agent(
                    self.db, agent_id=agent.id, organization_id=organization_id
                )
            ),
            *(
                ("watch", row)
                for row in await watch_repo.list_for_agent(
                    self.db, organization_id=organization_id, agent_id=agent.id
                )
            ),
            *(
                ("eval_suite", row)
                for row in await eval_suite_repo.list_for_agents(
                    self.db, [agent.id], organization_id=organization_id
                )
            ),
            *(
                ("exposure", row)
                for row in await agent_exposure_repo.list_for_agent(
                    self.db, agent_id=agent.id, organization_id=organization_id
                )
            ),
            *(
                ("embed", row)
                for row in await agent_embed_repo.list_for_agent(
                    self.db, agent_id=agent.id, organization_id=organization_id
                )
            ),
        ]:
            found[(kind, row.id)] = row
        live: list[tuple[UUID, _Item]] = []
        stale: list[UUID] = []
        for stop in await agent_archive_stop_repo.list_for_agent(
            self.db, organization_id=organization_id, agent_id=agent.id
        ):
            row = (
                await self._task(stop.item_id, organization_id)
                if stop.kind == "task"
                else found.get((stop.kind, stop.item_id))
            )
            if row is None or _is_on(row):
                stale.append(stop.id)
                continue
            kind = cast(ArchiveStopKind, stop.kind)
            live.append((stop.id, _Item(kind=kind, row=row, name=_name(kind, row, agent))))
        return live, stale

    async def _planned_tasks(self, agent: Agent, *, lock: bool) -> list[_Task]:
        """The tasks this agent is still to work on: planned, with their one-shot routine on."""
        tasks: list[_Task] = []
        for trigger in await agent_trigger_repo.list_for_agent(
            self.db, agent_id=agent.id, organization_id=agent.organization_id
        ):
            if trigger.one_shot is not True or not trigger.is_active:
                continue
            link = await task_repo.for_trigger(self.db, trigger.id)
            task = (
                await self._task(link.record_id, agent.organization_id, trigger=trigger, lock=lock)
                if link is not None
                else None
            )
            if task is not None and task.is_active:
                tasks.append(task)
        return tasks

    async def _task(
        self,
        record_id: UUID,
        organization_id: UUID,
        *,
        trigger: AgentTrigger | None = None,
        lock: bool = False,
    ) -> _Task | None:
        """The task on this record, or `None` once its record or board is gone or archived.

        Active while it is planned; a task in any other state is not the archive's
        to cancel, and one cancelled is what the card lists. A task on an archived
        board takes no writes, so it is left to its board's restore.

        With `lock`, the record is locked after its table, as every task write does,
        but without waiting: a task write holds its record and then waits for the
        agent the archive already holds. A task it holds is passed over; its routine
        stays on, and its next fire is refused and cancels it.
        """
        from app.repositories import virtual_table_repo

        record = await task_repo.record(self.db, record_id, organization_id)
        table = (
            await virtual_table_repo.get_table(
                self.db, record.table_id, organization_id=organization_id, for_share=lock
            )
            if record is not None
            else None
        )
        if record is None or table is None or table.archived_at is not None:
            return None
        if lock:
            record = await task_repo.record(
                self.db, record_id, organization_id, lock=True, skip_locked=True
            )
        board = (
            await task_repo.for_table(self.db, record.table_id, organization_id)
            if record is not None
            else None
        )
        if record is None or board is None:
            return None
        fields = from_cells(board, record.values)
        if fields.status not in {"planned", "cancelled"}:
            return None
        return _Task(
            id=record.id,
            title=fields.title,
            table_id=record.table_id,
            board=board,
            trigger=trigger,
            is_active=fields.status == "planned",
        )

    async def _unseen_tasks(self, ctx: AuthContext, items: list[_Item]) -> set[UUID]:
        """The tasks among `items` on boards the viewer cannot see: counted, never named.

        Assigning an agent does not share the task, so who may edit the agent learns
        only how many of these the archive reaches.
        """
        from app.services.task_access import board_allows

        return {
            item.row.id
            for item in items
            if isinstance(item.row, _Task)
            and not await board_allows(self.db, ctx, item.row.board, Perm.TABLES_VIEW)
        }
