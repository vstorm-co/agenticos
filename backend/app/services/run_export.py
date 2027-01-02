"""CSV export of run history, the approvals record and the spend breakdown.

Everything the Activity page shows on screen, taken off it: the rows somebody
reconciles against an invoice, hands to finance, or attaches to an audit. The
endpoint is the easy part; the six questions a bulk read of `agent_runs` raises
are the design, and each one is answered here rather than in the route.

**Tenancy.** An export carries the same gate as the tab it comes from - runs and
spend on `runs:view`, approvals on `approvals:decide` - and, for the two on
`runs:view`, the same `Scope.OWN` floor: a caller whose `runs:view` reaches
less than the whole organization exports only their own rows. The floor is a
`WHERE` in the query (:meth:`_own_floor` feeds a `user_id` clause), never a
filter applied after the fetch, so it cannot be widened by a query parameter -
a caller who also passes `user_id` has it overwritten with their own.

**Size.** No ceiling by nature, so one by design: a **mandatory date range**
refused when absent, and a **row cap** refused above it - `ExportTooLargeError`
naming the count and telling the caller to narrow the range. Not a streaming
response holding a connection while it serialises three years of history, and
not a silent truncation: a trimmed CSV is worse than a refused one, because a
spreadsheet sums whatever arrives. The cap is what lets this build the whole body
in memory on the request's own session and write the audit entry before the
response leaves, rather than on a `StreamingDBSession` that resolves too late to
record anything.

**Partial cost.** `cost_is_partial` is its own column on the runs export and
`partial_run_count` its own column on the spend export, so a floor survives a
spreadsheet sum. A run whose only model was unpriced exports its real
`cost_usd` - `0` - beside `cost_is_partial=true`, never a bare `0` a
reader takes for free.

**Delegated runs.** The runs export defaults to top-level rows only, exactly as
`GET /runs` does, so summing `cost_usd` gives the organization's bill and not
double it. The stance is in the file, not only the docs: every row carries a
`parent_run_id` column, blank for a run somebody started and set for a
delegation - so a reader who opts into `include_delegations` can see which rows
would double-count if summed whole.

**PII.** Each export ships exactly the identity its tab already shows and no
more. The runs table shows a `user_id` and no name, so the runs export ships
the UUID alone - a CSV of who-ran-what with names resolved is the per-person
table #37 refused, arriving as a download. The approvals queue already resolves
the two emails on screen, so the approvals export keeps them.

**Audit.** Every export writes one `audit_log` entry: a privileged bulk read,
cheap to record now and impossible to reconstruct later. The entry names the
window, the filters that were applied and the row count - never the request body
or a resolved row.
"""

import json
from dataclasses import fields, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID

from app.agents.failures import recorded_failure
from app.core.audit import record_audit
from app.core.permissions import Perm, Scope
from app.repositories import agent_run_repo
from app.repositories.agent_run import ApprovalFilters, RunFilters
from app.services.approvals import ApprovalService
from app.services.authz import PrincipalService
from app.services.exporting import (
    MAX_EXPORT_ROWS,
    ExportResult,
    guard_cap,
    require_range,
    stamp,
)
from app.services.exporting import (
    cell as _cell,
)
from app.services.exporting import (
    csv_document as _write,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.permissions import AuthContext
    from app.db.models.agent_run import AgentRun
    from app.repositories.agent_run import AgentSpendRow, ApprovalRow

_RUNS_HEADER = [
    "run_id",
    "agent_id",
    "agent_version_id",
    # The delegation stance, stated in the file: blank for a run somebody started,
    # set for a delegation whose cost is already inside its parent's row.
    "parent_run_id",
    "subagent_task_id",
    # PII: the identity the runs table shows, which is the id and not a name.
    "user_id",
    "surface",
    "status",
    "model_label",
    "provider",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "cost_usd",
    "cost_is_partial",
    "started_at",
    "ended_at",
    "error",
    "partial_reason",
    "surface_name",
    "found_nothing",
]

_APPROVALS_HEADER = [
    "approval_id",
    "run_id",
    "agent_id",
    "agent_name",
    "tool_id",
    "tool_args",
    "subagent_name",
    "subagent_agent_id",
    "status",
    "triggered_by_user_id",
    "triggered_by_email",
    "decided_by_user_id",
    "decided_by_email",
    "decided_at",
    "note",
    "created_at",
    "asked_in_chat_platform",
    "asked_in_chat_account",
    "asked_in_chat_handle",
    "asked_in_chat_bot",
]

_SPEND_HEADER = [
    "agent_id",
    "agent_name",
    "cost_usd",
    "run_count",
    "partial_run_count",
    "background_usd",
    "background_run_count",
    "background_partial_run_count",
]


class RunExportService:
    """CSV exports of run history, approvals and spend, gated and audited.

    Attributes:
        db: The request-scoped session. The whole export is read and the audit
            entry written on it, both before the response leaves - which the row
            cap is what makes safe.
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _own_floor(self, ctx: AuthContext) -> UUID | None:
        """The subject to pin the query to, or `None` for an organization-wide read.

        `None` when the caller holds `runs:view` at `Scope.ALL` (an app admin
        included, whose context holds every permission at that scope); their own
        id otherwise, which pins every row to runs they ran. The route has already
        refused a caller who holds `runs:view` at no scope at all.
        """
        if PrincipalService.scope_for(ctx, Perm.RUNS_VIEW) >= Scope.ALL:
            return None
        return ctx.subject_id

    async def export_runs(
        self,
        ctx: AuthContext,
        *,
        agent_id: UUID | None,
        parent_run_id: UUID | None,
        include_delegations: bool,
        filters: RunFilters,
    ) -> ExportResult:
        """Run history as CSV, over exactly the rows `GET /runs` would list.

        The same filters, the same top-level-only default and the same
        organization scope as the list route, so the file is *what is on screen*
        rather than a second query with its own semantics. The date range in
        `filters` is mandatory here where it is optional there, and the caller's
        `user_id` is overwritten with their own when the `Scope.OWN` floor binds. With
        `include_background=False` the file's name says so, because its costs then add
        up to less than the bill.
        """
        require_range(filters.started_from, filters.started_to)
        floor = self._own_floor(ctx)
        applied = filters if floor is None else replace(filters, user_id=floor)

        items, total = await agent_run_repo.list_runs(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            parent_run_id=parent_run_id,
            include_delegations=include_delegations,
            filters=applied,
            skip=0,
            limit=MAX_EXPORT_ROWS,
        )
        guard_cap(total, remedy="Narrow the date range and try again.")

        content = _write(_RUNS_HEADER, [_run_row(run) for run in items])
        now = datetime.now(UTC)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="runs.export",
            target_type="agent_run",
            details={
                "started_from": _cell(applied.started_from),
                "started_to": _cell(applied.started_to),
                "row_count": len(items),
                "scope": "own" if floor is not None else "organization",
                "include_delegations": include_delegations,
                "filters": _applied_run_filters(agent_id, parent_run_id, applied),
            },
        )
        kind = "runs" if applied.include_background else "runs_without_platform_work"
        return ExportResult(content=content, filename=stamp(kind, now, "csv"), row_count=len(items))

    async def export_approvals(
        self,
        ctx: AuthContext,
        *,
        filters: ApprovalFilters,
        oldest_first: bool,
    ) -> ExportResult:
        """The approvals record as CSV, over exactly the rows `GET /approvals` lists.

        The route checks organization-wide approval rights. Room calls also
        require current membership, just as on the queue.
        The two emails are kept because the queue already resolves them on screen. A
        chat stranger's call leaves them empty and fills the `asked_in_chat_*`
        columns instead: the publisher the run ran as did not ask.
        """
        require_range(filters.created_from, filters.created_to)

        items, total = await agent_run_repo.list_approvals(
            self.db,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            filters=filters,
            oldest_first=oldest_first,
            skip=0,
            limit=MAX_EXPORT_ROWS,
        )
        guard_cap(total, remedy="Narrow the date range and try again.")
        items = await ApprovalService(self.db).as_read_by(ctx, items)

        content = _write(_APPROVALS_HEADER, [_approval_row(row) for row in items])
        now = datetime.now(UTC)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="approvals.export",
            target_type="tool_approval",
            details={
                "created_from": _cell(filters.created_from),
                "created_to": _cell(filters.created_to),
                "row_count": len(items),
                "filters": _applied_approval_filters(filters),
            },
        )
        return ExportResult(
            content=content, filename=stamp("approvals", now, "csv"), row_count=len(items)
        )

    async def export_spend(
        self,
        ctx: AuthContext,
        *,
        since: datetime | None,
        until: datetime | None,
        group_id: UUID | None = None,
    ) -> ExportResult:
        """The per-agent spend breakdown as CSV, over the window the tab shows.

        One row per agent, the Spend tab's main table: its window share (top-level
        runs only, so the column sums to the bill), the runs behind it, how many
        could not be priced, and how much of each was platform work - which is inside
        them, not beside them. The tab's month-to-date and cap columns are left off,
        so every dollar column in the file shares one time base - the window it was
        asked for - and an agent that did nothing in it has no row. `group_id` narrows
        it to one group's people, as it does the tab. The `Scope.OWN` floor pins the
        sums to the caller's own runs when it binds.
        """
        since, until = require_range(since, until)
        floor = self._own_floor(ctx)

        rows = await agent_run_repo.spend_by_agent(
            self.db,
            organization_id=ctx.organization_id,
            since=since,
            until=until,
            month_since=None,
            user_id=floor,
            group_id=group_id,
        )
        guard_cap(
            len(rows),
            remedy="A spend export is one row per agent, so a narrower window will not shorten it.",
        )

        content = _write(_SPEND_HEADER, [_spend_row(row) for row in rows])
        now = datetime.now(UTC)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="spend.export",
            target_type="agent_run",
            details={
                "started_from": _cell(since),
                "started_to": _cell(until),
                "row_count": len(rows),
                "scope": "own" if floor is not None else "organization",
                "filters": [] if group_id is None else ["group_id"],
            },
        )
        return ExportResult(
            content=content, filename=stamp("spend", now, "csv"), row_count=len(rows)
        )


def _run_row(run: AgentRun) -> list[object]:
    """One run as a row, with the orphaned-delegation handle withheld.

    `subagent_task_id` is blanked whenever `parent_run_id` is null, the same
    guarantee `AgentRunRead` makes: deleting a parent nulls `parent_run_id` but
    leaves the handle, and a delegation handle that reaches no parent is worse
    than none. Every surface follows the rule; a CSV is a surface.
    """
    task_id = run.subagent_task_id if run.parent_run_id is not None else None
    return [
        run.id,
        run.agent_id,
        run.agent_version_id,
        run.parent_run_id,
        task_id,
        run.user_id,
        run.surface,
        run.status,
        run.model_label,
        run.provider,
        run.input_tokens,
        run.output_tokens,
        run.cache_read_tokens,
        run.cache_write_tokens,
        run.cost_usd,
        run.cost_is_partial,
        run.started_at,
        run.ended_at,
        recorded_failure(run.status, run.error),
        run.partial_reason,
        run.surface_name,
        run.found_nothing,
    ]


def _approval_row(row: ApprovalRow) -> list[object]:
    asker = row.asked_in_chat
    return [
        row.id,
        row.run_id,
        row.agent_id,
        row.agent_name,
        row.tool_id,
        _json_args(row.tool_args),
        row.subagent_name,
        row.subagent_agent_id,
        row.status,
        row.triggered_by_user_id,
        row.triggered_by_email,
        row.decided_by_user_id,
        row.decided_by_email,
        row.decided_at,
        row.note,
        row.created_at,
        asker.platform if asker else None,
        asker.name if asker else None,
        asker.handle if asker else None,
        asker.bot_name if asker else None,
    ]


def _spend_row(row: AgentSpendRow) -> list[object]:
    """One agent's window figures only.

    `month_to_date_usd` and `monthly_cap_usd` are on the Spend tab but not here:
    they read a calendar month while `cost_usd` reads the export's window, and two
    dollar columns on two time bases side by side in a downloaded file are summed
    across by a reader who cannot see the difference. The export carries one time
    base, the window it was asked for.
    """
    return [
        row.agent_id,
        row.agent_name,
        row.cost_usd,
        row.run_count,
        row.partial_run_count,
        row.background_usd,
        row.background_run_count,
        row.background_partial_run_count,
    ]


def _json_args(args: dict[str, object]) -> str:
    """A tool call's arguments as a JSON string in one cell.

    JSON rather than a Python `repr`, so the arguments an approval authorised
    read back the way they were sent - and `csv` quotes the commas and quotes
    inside it, so the cell survives whatever the arguments contain.
    """
    return json.dumps(args, default=str, sort_keys=True)


def _applied_run_filters(
    agent_id: UUID | None, parent_run_id: UUID | None, filters: RunFilters
) -> list[str]:
    """The names of the filters that narrowed a run export, for the audit entry.

    Names, not values: the audit trail records that the export was narrowed by
    `status` and `surface`, not what to - the same rule an audit of an update
    records the fields touched rather than the body submitted. The window is not
    among them, because the entry gives its dates.
    """
    named = {"agent_id": agent_id is not None, "parent_run_id": parent_run_id is not None}
    for field in fields(filters):
        if field.name not in ("started_from", "started_to"):
            named[field.name] = getattr(filters, field.name) != field.default
    return sorted(name for name, present in named.items() if present)


def _applied_approval_filters(filters: ApprovalFilters) -> list[str]:
    named = {
        "statuses": bool(filters.statuses),
        "triggered_by_user_id": filters.triggered_by_user_id is not None,
    }
    return sorted(name for name, present in named.items() if present)
