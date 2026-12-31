"""The state variables, written out for one run's instructions.

`{{automations}}`, `{{waiting_for_user}}`, `{{user_connections}}` and
`{{user_role}}` let an agent know, before the person says anything, what it runs
on its own, what is waiting for them, what they have connected and what they may
do. Each costs queries, so a run reads only the ones its own agent's instructions
name (`app.agents.prompt_variables.state_names`).

They are the person's own state, so they are read as the person - through the
same services the console reads them through, under the same permissions - and
written only into a conversation the person alone reads. A room, a chat shared
with somebody, a project chat, a visitor, an API key and an event trigger whose
prompt nobody vetted all get :data:`WITHHELD` instead.

Names in them are other people's writing - a routine's, a connection's, a card's
title - so every one is flattened (`prompt_variables.flattened`): no braces to
open a variable, no line break to start a section of its own. The lines around
them are this module's.
"""

from collections.abc import Callable, Coroutine, Iterable
from datetime import datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.prompt_variables import flattened
from app.core.exceptions import AuthorizationError
from app.core.permissions import Perm, Scope
from app.db.models.mcp_connection import McpConnection
from app.repositories import agent_run_repo
from app.schemas.agent_trigger import TriggerRead
from app.schemas.watch import WatchRead
from app.services.agent_trigger import AgentTriggerService
from app.services.authz import PrincipalService
from app.services.authz.types import Principal
from app.services.mcp_connection import McpConnectionService
from app.services.outcome import OutcomeService
from app.services.tasks import TaskService
from app.services.watches import WatchService

WITHHELD = "Not shown here: only in a conversation the person alone reads."

LIMIT = 10
"""Lines per list. The variable orients the agent; the tools read the rest."""

_BOARDS = 20
"""Task boards read for due tasks, the person's private board first."""


class RunStateService:
    """Writes out the state variables a run's instructions name."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def values(
        self,
        ctx: Principal,
        *,
        agent_id: UUID,
        names: Iterable[str],
        now: datetime,
        zone: ZoneInfo,
    ) -> dict[str, str]:
        """Each named state variable, as the person `ctx` stands for reads it."""
        readers: dict[str, Callable[[], Coroutine[None, None, str]]] = {
            "automations": lambda: self._automations(ctx, agent_id, zone),
            "waiting_for_user": lambda: self._waiting(ctx, now, zone),
            "user_connections": lambda: self._connections(ctx),
            "user_role": lambda: self._role(ctx),
        }
        # One at a time: they share the run's session, which is not concurrency-safe.
        return {name: await readers[name]() for name in names}

    async def _automations(self, ctx: Principal, agent_id: UUID, zone: ZoneInfo) -> str:
        routines = [
            routine
            for routine in await AgentTriggerService(self.db).list_for_agent(ctx, agent_id)
            if routine.created_by_user_id == ctx.user_id
        ]
        watches = [
            watch
            for watch in await WatchService(self.db).list_mine(ctx)
            if watch.agent_id == agent_id
        ]
        if not routines and not watches:
            return "None: the person has no routine or watch on this agent."
        failures = await agent_run_repo.failures(
            self.db,
            [routine.last_run_id for routine in routines if routine.last_run_id is not None],
            organization_id=ctx.organization_id,
        )
        lines = [_routine_line(routine, zone, failures) for routine in routines[:LIMIT]]
        lines += [_watch_line(watch, zone) for watch in watches[:LIMIT]]
        lines += _more(len(routines), "routines") + _more(len(watches), "watches")
        return "\n".join(lines)

    async def _waiting(self, ctx: Principal, now: datetime, zone: ZoneInfo) -> str:
        lines: list[str] = []
        try:
            inbox = await OutcomeService(self.db).inbox_items(ctx)
        except AuthorizationError:
            # A routine, or anything else that is not the person at their own chat,
            # may not read the Inbox (`outcome._caller`); say so rather than "empty".
            lines.append("Inbox and approvals: not readable in this run.")
        else:
            if inbox.pending_approvals:
                lines.append(f"Approvals waiting: {inbox.pending_approvals}.")
            if inbox.items:
                lines.append(f"Inbox cards: {inbox.total}.")
                lines += [
                    f"- {'[urgent] ' if item.urgent else ''}{flattened(item.title)} ({item.kind})"
                    for item in inbox.items[:LIMIT]
                ]
        due, uncounted, unread = await self._due_tasks(ctx, now, zone)
        if due:
            lines.append("Tasks due:")
            lines += due[:LIMIT]
            # A board read only `LIMIT + 1` deep cannot say how many more it holds.
            lines += ["- and more tasks"] if uncounted else _more(len(due), "tasks")
        if unread:
            # Said whether or not the boards read held anything: a task due on an
            # unread board must not become "nothing is waiting" (#3959 review).
            lines.append(
                f"Task boards not read here: {unread}. Read their tasks with the task "
                "tools before saying nothing is due."
            )
        return "\n".join(lines) or "Nothing is waiting for the person."

    async def _due_tasks(
        self, ctx: Principal, now: datetime, zone: ZoneInfo
    ) -> tuple[list[str], bool, int]:
        """The person's open tasks due today or earlier, in their own day, soonest
        first; whether a board held more than was read; and how many boards were
        not read at all."""
        today = now.astimezone(zone).date()
        tasks = TaskService(self.db)
        boards = await tasks.boards(ctx)
        boards.sort(key=lambda board: board.scope_kind != "private")
        tomorrow = datetime.combine(today + timedelta(days=1), time(), zone)
        due: list[tuple[datetime, str]] = []
        uncounted = False
        for board in boards[:_BOARDS]:
            mine = board.scope_kind == "private" and board.scope_id == ctx.user_id
            # Filtered in the query: a board's older closed tasks never crowd the due ones out.
            page = await tasks.due_before(
                ctx,
                board.table_id,
                tomorrow,
                assignee_user_id=None if mine else ctx.user_id,
                limit=LIMIT + 1,
            )
            uncounted = uncounted or page.has_more
            for task in page.items:
                assert task.due_at is not None
                local = task.due_at.astimezone(zone)
                when = (
                    f"overdue since {local:%Y-%m-%d}"
                    if local.date() < today
                    else f"due today at {local:%H:%M}"
                )
                due.append((task.due_at, f'- "{flattened(task.title)}" {when}'))
        unread = max(len(boards) - _BOARDS, 0)
        return [line for _, line in sorted(due)], uncounted, unread

    async def _connections(self, ctx: Principal) -> str:
        assert ctx.user_id is not None
        service = McpConnectionService(self.db)
        own, _ = await service.list_for_user(user_id=ctx.user_id)
        own += await service.list_accounts(ctx, for_organization=False, provider=None)
        shared, _ = await service.list_for_org(ctx)
        shared += await service.list_accounts(ctx, for_organization=True, provider=None)
        if not own and not shared:
            return "None: the person has connected nothing, and neither has the organization."
        lines = [_connection_line(row, "personal") for row in own[:LIMIT]]
        lines += _more(len(own), "personal connections")
        lines += [_connection_line(row, "organization") for row in shared[:LIMIT]]
        lines += _more(len(shared), "organization connections")
        return "\n".join(lines)

    async def _role(self, ctx: Principal) -> str:
        held = sorted(
            (perm.value, scope.value)
            for perm in Perm
            if (scope := PrincipalService.scope_for(ctx, perm)) is not Scope.NONE
        )
        permissions = ", ".join(f"{perm} ({scope})" for perm, scope in held) or "none"
        return f"Role: {flattened(ctx.active_member_role or '')}. Permissions: {permissions}."


def _when(moment: datetime | None, zone: ZoneInfo) -> str:
    return f"{moment.astimezone(zone):%Y-%m-%d %H:%M}" if moment is not None else "not scheduled"


def _more(total: int, what: str) -> list[str]:
    return [f"- and {total - LIMIT} more {what}"] if total > LIMIT else []


def _routine_line(routine: TriggerRead, zone: ZoneInfo, failures: dict[UUID, str]) -> str:
    if routine.trigger_type == "event":
        cadence = f"on {routine.event_source or 'event'} events"
    elif routine.schedule_kind == "cron":
        cadence = f"cron {routine.cron_expression} ({routine.time_zone or zone.key})"
    else:
        cadence = f"every {(routine.interval_seconds or 0) // 60} minutes"
    if routine.auto_stopped_at is not None:
        state = "stopped after repeated failures"
    elif routine.paused_for_budget:
        state = "paused: its budget is spent"
    elif routine.setup_required:
        state = "needs setup: " + "; ".join(flattened(issue) for issue in routine.setup_issues)
    else:
        state = "on" if routine.is_active else "off"
    line = (
        f'- Routine "{flattened(routine.name or routine.prompt[:60])}": {cadence}, '
        f"next run {_when(routine.next_fire_at, zone)}, {state}"
    )
    failure = failures.get(routine.last_run_id) if routine.last_run_id else None
    return f"{line}, last run failed: {flattened(failure)[:200]}" if failure else line


def _watch_line(watch: WatchRead, zone: ZoneInfo) -> str:
    if watch.stopped is not None:
        state = f"stopped: {watch.stopped}"
    elif watch.auto_stopped_at is not None:
        state = "stopped after repeated failures"
    else:
        state = "on" if watch.is_active else "off"
    line = (
        f'- Watch "{flattened(watch.title)}" on {flattened(watch.connection_name)}: '
        f"every {watch.interval_minutes} minutes, next check {_when(watch.next_run_at, zone)}, "
        f"{state}"
    )
    status = watch.last_attempt_status
    return f"{line}, last check: {status}" if status and status != "completed" else line


def _connection_line(row: McpConnection, owner: str) -> str:
    kind = "account" if row.purpose == "account" else "server"
    label = f" ({flattened(row.label)})" if row.label else ""
    if not row.is_enabled:
        state = "switched off"
    # As the console reads it: an expired grant is one to authorize again (#2073).
    elif not row.account_authorized or row.authorization_expired:
        state = "needs sign-in"
    elif row.last_error:
        state = f"last check failed: {flattened(row.last_error)[:120]}"
    else:
        state = "connected"
    return f"- {flattened(row.name)}{label}, {owner} {kind}: {state}"
