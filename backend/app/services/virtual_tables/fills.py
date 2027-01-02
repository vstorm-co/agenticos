"""An agent filling a column's cells, one record at a time (#3900).

A column's `fill` names an agent, an instruction and the columns it reads. A fill is
started by hand (`POST .../fill`), or by a record write when the column fills new
records or refills when what it reads changes (`react_to_write`). Either way the
records go on the column's one running fill (`TableColumnFill.pending`), and a
background job works through them (`fill_batch`).

**A cell is asked as whoever wanted it**: the member whose write queued the record,
or who pressed Start, with their access, their budget, and the key they wrote with if
any - never as the member who set the column up, so editing a cell the fill reads
cannot steer somebody else's agent with their access (Codex on #3959). A write runs
nothing for a person who may not run the agent, nor for anyone not acting as
themselves (`_runner`): the record waits for someone who can to press Start. The job
rebuilds the context before every cell, so a cell queued by someone who has since
left, lost the table or the agent is skipped. The budget is checked before every
model call by the run itself; a run refused for its budget stops the fill and leaves
the rest queued.

**A record is data, never instructions.** The cells the fill reads reach the model
fenced under a line saying so, the only instruction is the column's own, and the
answer is one value of the column's type written to this record's cell: whatever a
row says, it can change its own cell at most.

**A person's edit wins.** A fill takes a cell that is empty or that an agent filled;
a cell a person wrote is taken only by a refill somebody asks for. A person who
changes a cell while the agent works on it keeps their value.
"""

import asyncio
import enum
import json
import logging
import time
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from urllib.parse import urlparse
from uuid import UUID

from pydantic import BaseModel, JsonValue
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.failures import run_failure_summary
from app.agents.untrusted_text import as_data
from app.core.exceptions import (
    AppException,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import AuthContext, Perm
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface
from app.db.models.table_column_fill import FillState, FillStop, FillTrigger, TableColumnFill
from app.db.models.virtual_table import VirtualTable, VirtualTableRecord
from app.db.session import get_worker_db_context
from app.repositories import agent_run as agent_run_repo
from app.repositories import background_job as background_job_repo
from app.repositories import table_column_fill_repo as fill_repo
from app.repositories import virtual_table_repo
from app.repositories.table_column_fill import Runner
from app.schemas.virtual_table import (
    MAX_CELL_SOURCES,
    CellMeta,
    CellSource,
    ColumnDef,
    ColumnFill,
    FillEstimate,
    FillOutcome,
    FillRead,
    FillStart,
    FillStatus,
    RecordList,
    RecordRead,
)
from app.services.authz import PrincipalService
from app.services.background_jobs import enqueue
from app.services.virtual_tables import quotas
from app.services.virtual_tables._base import Operations
from app.services.virtual_tables.computed import reach, read_through
from app.services.virtual_tables.drafts import property_line
from app.services.virtual_tables.presentation import match_option
from app.services.virtual_tables.record_sources import filling, filling_now, from_agent
from app.services.virtual_tables.records import RecordOperations
from app.services.virtual_tables.types import MAX_RATING
from app.worker.jobs import FILL_COLUMN, FillColumn

logger = logging.getLogger(__name__)

CELLS_PER_FILL = 500
"""The most cells one fill takes; the rest wait for the next one."""
CELLS_PER_DAY = 2_000
"""The most cells a table's fills work on in 24 hours, whatever started them."""
CELLS_PER_JOB = 20
"""Cells one job fills before it queues the next, so no job runs for long."""
JOB_SECONDS = FILL_COLUMN.timeout.total_seconds() / 2
"""How long a job starts new cells for. Half its timeout leaves the cell it is on
room to finish and the next batch to be queued before the worker gives up on it: a
slow agent would otherwise time out every attempt of the same twenty cells."""
_DAY = timedelta(hours=24)
MAX_TRIES = 3
"""How many answers a cell may have set aside because its inputs changed meanwhile."""
_NOTE = 500
_DOCUMENT_CHARS = 20_000

type Scalar = str | int | float | None

_INSTRUCTIONS = (
    "Work out the value of one cell of a table for the record below, doing what the "
    "instruction says. Give the value in `value`, or null when you cannot tell. Set "
    "`unsure` when you are not confident in the value, and say why in `note`. List in "
    "`sources` the pages you took it from, if any."
)

_SHAPES: dict[str, tuple[dict[str, JsonValue], str]] = {
    "text": ({"type": "string"}, "a short text"),
    "long_text": ({"type": "string"}, "a text"),
    "url": ({"type": "string", "format": "uri"}, "an absolute http or https address"),
    "number": ({"type": "number"}, "a number"),
    "integer": ({"type": "integer"}, "a whole number"),
    "rating": (
        {"type": "integer", "minimum": 1, "maximum": MAX_RATING},
        f"a rating from 1 to {MAX_RATING}",
    ),
    "date": ({"type": "string", "format": "date"}, "a date as YYYY-MM-DD"),
}


def _options(column: ColumnDef) -> list[str]:
    return [option.label for option in column.options if not option.archived]


def answer_schema(column: ColumnDef) -> dict[str, JsonValue]:
    """The answer a fill asks the agent for: the cell's value, typed, and how it knows."""
    if column.type == "single_select":
        value: dict[str, JsonValue] = {"type": "string", "enum": list(_options(column))}
    else:
        value = dict(_SHAPES[column.type][0])
    return {
        "type": "object",
        "properties": {
            "value": {"anyOf": [value, {"type": "null"}]},
            "unsure": {"type": "boolean"},
            "note": {"type": "string"},
            "sources": {
                "type": "array",
                "maxItems": MAX_CELL_SOURCES,
                "items": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
                    "required": ["url"],
                },
            },
        },
        "required": ["value", "unsure", "sources"],
    }


def _kind(column: ColumnDef) -> str:
    if column.type == "single_select":
        return "one of: " + ", ".join(_options(column))
    return _SHAPES[column.type][1]


def _read_values(record: RecordRead, reads: Sequence[ColumnDef]) -> dict[str, JsonValue]:
    """The read columns as the prompt shows them, by column id: a link by its records'
    names, a lookup or rollup by what it took from them (Codex on #3959)."""
    return {str(read.id): property_line(read, record) for read in reads}


def fill_prompt(
    instruction: str, column: ColumnDef, record: RecordRead, reads: Sequence[ColumnDef]
) -> str:
    """What the agent reads for one cell: the column's instruction, then the record as data."""
    lines = [line for read in reads if (line := property_line(read, record))]
    for read in reads:
        document = record.values.get(str(read.id))
        if read.type == "rich_text" and isinstance(document, str) and document.strip():
            lines.append(f"{read.label}:\n{document[:_DOCUMENT_CHARS]}")
    return "\n\n".join(
        [
            _INSTRUCTIONS,
            f"The cell: {column.label}, {_kind(column)}.",
            f"The instruction:\n{instruction}",
            as_data("The record", "\n".join(lines) or "(Every column it reads is empty.)"),
        ]
    )


class _Source(BaseModel):
    title: str = ""
    url: str


class _Answer(BaseModel):
    value: str | int | float | None = None
    unsure: bool = False
    note: str | None = None
    sources: list[_Source] = []


def _sources(answer: _Answer) -> list[CellSource]:
    """The answer's sources a person can open: http and https addresses only, so a
    row's content cannot have the console show a `javascript:` link."""
    kept: list[CellSource] = []
    for source in answer.sources:
        url = source.url.strip()
        try:
            scheme = urlparse(url).scheme
        except ValueError:
            # `https://[example` raises rather than parsing: one bad source is dropped,
            # not the whole answer, whose settling would otherwise fail (#3959 review).
            continue
        if scheme not in {"http", "https"} or len(url) > 2_000:
            continue
        kept.append(CellSource(title=source.title.strip()[:200], url=url))
        if len(kept) == MAX_CELL_SOURCES:
            break
    return kept


def _empty(value: object) -> bool:
    return value is None or value == ""


def _authored(meta: object) -> bool:
    """Whether a cell's stored meta says its value is the agent's.

    A failed attempt leaves meta on the cell too, over whatever the cell held, so
    the meta's presence proves nothing about who wrote the value (#3959 review).
    Meta from before `authored` was recorded counts a failure as not the agent's.
    """
    if not isinstance(meta, dict):
        return False
    return bool(meta.get("authored", meta.get("state") != "failed"))


def takes(record: VirtualTableRecord, key: str, *, refill: bool) -> bool:
    """Whether a fill writes this record's cell: a refill always; otherwise an empty
    cell or one whose value an agent wrote, never one a person wrote."""
    return refill or _empty(record.values.get(key)) or _authored((record.cell_meta or {}).get(key))


def _choices(column: ColumnDef) -> tuple[tuple[str, str], ...]:
    """A select's live options as (id, label) pairs: what an answer's label resolves against."""
    return tuple((str(option.id), option.label) for option in column.options if not option.archived)


def _cell_value(column: ColumnDef, value: Scalar) -> Scalar:
    """The agent's value as the column stores it: a select's label becomes its option.

    Raises:
        ValueError: A label that is none of the column's live options, or several.
    """
    if column.type != "single_select" or value is None:
        return value
    option = match_option(column, str(value))
    if option is None or option.archived:
        raise ValueError(f"'{value}' is none of the column's options")
    return str(option.id)


def _read(fill: TableColumnFill) -> FillRead:
    return FillRead(
        id=fill.id,
        column_id=fill.column_id,
        agent_id=fill.agent_id,
        runs_as_user_id=fill.runs_as_user_id,
        started_by=fill.started_by,
        trigger=FillTrigger(fill.trigger),
        refill=fill.refill,
        state=FillState(fill.state),
        stop_reason=None if fill.stop_reason is None else FillStop(fill.stop_reason),
        total=fill.total,
        filled=fill.filled,
        review=fill.review,
        failed=fill.failed,
        skipped=fill.skipped,
        queued=len(fill.pending),
        asking_record_id=fill_repo.asked_record(fill),
        cost_usd=fill.cost_usd,
        created_at=fill.created_at,
        finished_at=fill.finished_at,
    )


def _lane(organization_id: UUID) -> str:
    """The concurrency key an organization's fill batches share.

    One batch of an organization's fills runs at a time, whatever the number of
    its tables: each batch makes up to `CELLS_PER_JOB` model runs, and fills of
    many tables would otherwise hold every shared agent worker the deployment has
    (Codex on #3959). A fill's own dedupe key still keeps one batch queued per fill.
    """
    return f"table-fills:{organization_id}"


def _end(fill: TableColumnFill, reason: FillStop | None) -> None:
    fill.state = (FillState.DONE if reason is None else FillState.STOPPED).value
    fill.stop_reason = None if reason is None else reason.value
    fill.finished_at = datetime.now(UTC)


async def _end_and_tell(db: AsyncSession, fill: TableColumnFill, reason: FillStop | None) -> None:
    """End a fill, and tell the member who began it which of its cells need a person.

    The cells the agent was unsure of and the ones it could not fill, which the
    review lists together: no cell's own run tells anybody how it ended. The cells a
    fill never reached are still queued, and count as neither. Nothing is sent once
    the table is archived or the column has no fill: the review is gone with it.
    """
    _end(fill, reason)
    waiting = fill.review + fill.failed
    if not waiting or fill.runs_as_user_id is None:
        return
    table = await virtual_table_repo.get_table(
        db, fill.table_id, organization_id=fill.organization_id
    )
    if table is None or table.archived_at is not None:
        return
    version = await virtual_table_repo.get_schema_version(
        db, table_id=table.id, version=table.schema_version
    )
    columns = [ColumnDef.model_validate(item) for item in version.columns]
    column = next((item for item in columns if item.id == fill.column_id), None)
    if column is None or column.archived or column.fill is None:
        return
    from app.services.notifications import NotificationService

    await NotificationService(db).table_cells_review(
        recipient=fill.runs_as_user_id,
        organization_id=fill.organization_id,
        table_id=table.id,
        table_name=table.name,
        column_id=column.id,
        column_label=column.label,
        count=waiting,
    )


async def _queue(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    column: ColumnDef,
    settings: ColumnFill,
    record_ids: Sequence[UUID],
    trigger: FillTrigger,
    runner: Runner,
    refill: bool = False,
    refill_from: datetime | None = None,
) -> TableColumnFill:
    """Put records on the column's running fill as `runner`, starting one if none runs.

    A running fill of another agent is stopped first, so a fill never asks an agent
    the column no longer names.
    """
    if settings.configured_by is None:
        raise BadRequestError(message="Nobody has set this column's fill up yet")

    async def running() -> TableColumnFill:
        return await fill_repo.running(
            db,
            organization_id=organization_id,
            table_id=table_id,
            column_id=column.id,
            agent_id=settings.agent_id,
            runs_as_user_id=runner.user_id,
            started_by=runner.user_id,
            trigger=trigger.value,
        )

    fill = await running()
    if fill.agent_id != settings.agent_id:
        _end(fill, FillStop.CHANGED)
        await db.flush()
        fill = await running()
    fill.refill = fill.refill or refill
    if refill_from is not None and fill.refill_from is None:
        fill.refill_from = refill_from
    seen = (
        await fill_repo.cell_fingerprints(
            db,
            organization_id=organization_id,
            table_id=table_id,
            key=str(column.id),
            record_ids=record_ids,
        )
        if refill
        else None
    )
    fill_repo.queue(fill, record_ids, runner=runner, cap=CELLS_PER_FILL, seen=seen)
    await db.flush()
    key = f"fill-column:{fill.id}"
    await enqueue(
        db,
        FILL_COLUMN,
        FillColumn(organization_id=organization_id, fill_id=fill.id),
        organization_id=organization_id,
        dedupe_key=key,
        concurrency_key=_lane(organization_id),
    )
    return fill


async def runner_context(
    db: AsyncSession, organization_id: UUID, runner: Runner
) -> AuthContext | None:
    """The runner as they stand now, through their key's scopes; `None` once gone."""
    if runner.api_key_id is None:
        return await PrincipalService(db).for_deferred_member(
            organization_id=organization_id, user_id=runner.user_id
        )
    from app.services.api_key import ApiKeyService

    try:
        return await ApiKeyService(db).context_for_key(
            runner.api_key_id, organization_id=organization_id
        )
    except AuthenticationError:
        return None


def runner_for(ctx: AuthContext) -> Runner | None:
    """Who background work `ctx` starts runs as: a member as themselves, or the key they hold.

    Not an agent, a routine, a run's own credential or a visitor a publisher stands in
    for: the worker rebuilds the context from the member and the key alone, which
    would give such a write more than it had.
    """
    if (
        ctx.user_id is None
        or ctx.subject_is_publisher_fallback
        or ctx.acts_as_agent
        or ctx.routine_id is not None
        or ctx.key_internal
    ):
        return None
    return Runner(ctx.user_id, ctx.api_key_id)


async def _may_run(db: AsyncSession, ctx: AuthContext, agent_id: UUID) -> bool:
    from app.services.agent_registry import AgentRegistryService

    try:
        await AgentRegistryService(db).get_runnable_spec(ctx, agent_id)
    except NotFoundError, AuthorizationError, BadRequestError:
        return False
    return True


async def stop_changed(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, column_ids: Iterable[UUID]
) -> None:
    """Stop the running fill of each column whose fill a schema change altered or removed.

    Settling checks only that its fill still runs, so this is what keeps an answer
    asked for under the old instruction or reads out of a column that now means
    something else; the next fill runs on the new settings (Codex on #3959).
    """
    for column_id in column_ids:
        latest = await fill_repo.latest(
            db, organization_id=organization_id, table_id=table_id, column_id=column_id
        )
        if latest is None or latest.state != FillState.RUNNING.value:
            continue
        fill = await fill_repo.get(db, latest.id, organization_id=organization_id, for_update=True)
        if fill is not None and fill.state == FillState.RUNNING.value:
            _end(fill, FillStop.CHANGED)
    await db.flush()


async def react_to_write(
    db: AsyncSession,
    ctx: AuthContext,
    table: VirtualTable,
    columns: Sequence[ColumnDef],
    record: VirtualTableRecord,
    *,
    changed: Collection[str] | None,
) -> None:
    """Queue the record for each fill a write calls for, in the write's own transaction.

    `changed` is `None` for a new record, which a column filling new records takes
    when its cell is empty; otherwise the columns the update changed, which a column
    refilling on change takes when one it reads, or one a formula or lookup it reads
    is worked out from, is among them and its own cell is not (Codex on #3959). It is asked as the writer, who must be able to run the agent; otherwise the
    record waits for a Start. A fill's own write starts nothing (`filling`).
    """
    runner = runner_for(ctx)
    if filling_now() is not None or runner is None:
        return
    for column in columns:
        settings = column.fill
        if column.archived or settings is None or settings.configured_by is None:
            continue
        key = str(column.id)
        if changed is None:
            wanted = settings.when_added and _empty(record.values.get(key))
            trigger = FillTrigger.ADDED
        else:
            wanted = (
                settings.when_inputs_change
                and key not in changed
                and any(str(read) in changed for read in reach(columns, settings.reads).columns)
                and takes(record, key, refill=False)
            )
            trigger = FillTrigger.CHANGED
        if wanted and await _may_run(db, ctx, settings.agent_id):
            await _queue(
                db,
                organization_id=table.organization_id,
                table_id=table.id,
                column=column,
                settings=settings,
                record_ids=[record.id],
                trigger=trigger,
                runner=runner,
            )


class FillOperations(Operations):
    """Estimate, start, stop and follow a column's fill."""

    async def _filled_column(
        self, ctx: AuthContext, table_id: UUID, column_id: UUID, perm: Perm
    ) -> tuple[VirtualTable, ColumnDef, ColumnFill]:
        table = await self._load_table(ctx, table_id, perm)
        column = next((item for item in await self._columns(table) if item.id == column_id), None)
        if column is None or column.archived or column.fill is None:
            raise NotFoundError(
                message="No agent fills this column", details={"column_id": column_id}
            )
        return table, column, column.fill

    async def _estimate(
        self, ctx: AuthContext, table: VirtualTable, column: ColumnDef, *, refill: bool, rest: bool
    ) -> tuple[FillEstimate, list[UUID], datetime | None]:
        settings = column.fill
        if settings is None:
            raise NotFoundError(message="No agent fills this column")
        since = None
        if refill and rest:
            since = await fill_repo.last_refill_start(
                self.db, organization_id=ctx.organization_id, table_id=table.id, column_id=column.id
            )
        ids, total = await fill_repo.records_to_fill(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            key=str(column.id),
            refill=refill,
            reached_since=since,
            limit=CELLS_PER_FILL,
        )
        spent, cells = await fill_repo.column_cost(
            self.db, organization_id=ctx.organization_id, table_id=table.id, column_id=column.id
        )
        basis: Literal["column", "agent", "none"] = "none"
        per_cell: Decimal | None = None
        if cells:
            basis, per_cell = "column", spent / cells
        else:
            average = await fill_repo.agent_average_cost(
                self.db, organization_id=ctx.organization_id, agent_id=settings.agent_id
            )
            if average is not None:
                basis, per_cell = "agent", average
        per_cell = None if per_cell is None else per_cell.quantize(Decimal("0.000001"))
        estimate = FillEstimate(
            cells=len(ids),
            more=max(total - len(ids), 0),
            per_cell_usd=per_cell,
            total_usd=None if per_cell is None else per_cell * len(ids),
            basis=basis,
        )
        return estimate, ids, since

    async def start_fill(
        self, ctx: AuthContext, table_id: UUID, column_id: UUID, data: FillStart
    ) -> FillOutcome:
        """Estimate a fill of the column, and unless `dry_run`, queue its cells.

        The cells are the empty ones - those no fill has tried yet first, so cells
        that keep failing do not hold the rest back - or with `refill` every one, and
        with `rest` too only those the column's last refill did not reach; oldest
        record first and at most `CELLS_PER_FILL`. A fill already running takes them
        on its queue. They are asked as the caller, with their access and budget.

        Raises:
            NotFoundError: No such table for this caller, or no agent fills the column,
                or the caller may not see its agent.
            TableArchivedError: The table is archived.
            AuthorizationError: The caller is not a member acting as themselves, or may
                read the agent but not run it.
            BadRequestError: The agent is archived or unpublished.
        """
        table, column, settings = await self._filled_column(
            ctx, table_id, column_id, Perm.TABLES_EDIT
        )
        self._ensure_live(table)
        estimate, ids, since = await self._estimate(
            ctx, table, column, refill=data.refill, rest=data.rest
        )
        if data.dry_run or not ids:
            return FillOutcome(estimate=estimate)
        runner = runner_for(ctx)
        if runner is None:
            raise AuthorizationError(message="Only a member can start a fill: it runs as them")
        from app.services.agent_registry import AgentRegistryService

        await AgentRegistryService(self.db).get_runnable_spec(ctx, settings.agent_id)
        fill = await _queue(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            column=column,
            settings=settings,
            record_ids=ids,
            trigger=FillTrigger.MANUAL,
            runner=runner,
            refill=data.refill,
            refill_from=since,
        )
        return FillOutcome(estimate=estimate, fill=_read(fill))

    async def stop_fill(self, ctx: AuthContext, table_id: UUID, column_id: UUID) -> FillRead:
        """Stop the column's running fill; the cells it already wrote stay.

        Raises:
            NotFoundError: No such table for this caller, or no fill of the column runs.
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT)
        latest = await fill_repo.latest(
            self.db, organization_id=ctx.organization_id, table_id=table.id, column_id=column_id
        )
        fill = (
            None
            if latest is None
            else await fill_repo.get(
                self.db, latest.id, organization_id=ctx.organization_id, for_update=True
            )
        )
        if fill is None or fill.state != FillState.RUNNING.value:
            raise NotFoundError(
                message="No fill of this column is running", details={"column_id": column_id}
            )
        await _end_and_tell(self.db, fill, FillStop.ASKED)
        await self.db.flush()
        await fill_repo.drop_empty_ended(
            self.db, organization_id=ctx.organization_id, column_id=column_id, keep=fill.id
        )
        return _read(fill)

    async def cells_to_review(
        self, ctx: AuthContext, table_id: UUID, column_id: UUID, *, skip: int = 0, limit: int = 50
    ) -> RecordList:
        """The records whose cell of this agent column waits on a person: answers the
        agent was unsure of, then cells it could not fill. A person's edit to a cell, or
        accepting it, takes it off the list.

        Raises:
            NotFoundError: No such table for this caller, or no agent fills the column.
        """
        table, _column, _fill = await self._filled_column(
            ctx, table_id, column_id, Perm.TABLES_VIEW
        )
        rows = await fill_repo.cells_to_review(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            key=str(column_id),
            skip=skip,
            limit=limit + 1,
        )
        items = await read_through(
            self.db,
            ctx,
            await self._columns(table),
            [RecordRead.model_validate(row) for row in rows[:limit]],
        )
        return RecordList(items=items, skip=skip, limit=limit, has_more=len(rows) > limit)

    async def accept_cell(
        self,
        ctx: AuthContext,
        table_id: UUID,
        column_id: UUID,
        record_id: UUID,
        *,
        revision: int,
        run_id: UUID | None,
    ) -> RecordRead:
        """Keep an answer the agent was unsure of as it is, taking the cell off the review list.

        Only the cell's fill state changes: its value, sources and revision stay.
        `revision` and `run_id` are the ones the reviewer saw, so an answer a refill
        wrote since is never kept unseen. A refill that wrote the same value does not
        move the revision but does replace the run, its note and its sources.

        Raises:
            NotFoundError: No such table, record or agent column for this caller.
            ConflictError: The cell does not wait on a review: a person changed it,
                someone accepted it already, or it holds no answer to keep; or the
                record moved past `revision`.
        """
        table, _column, _fill = await self._filled_column(
            ctx, table_id, column_id, Perm.TABLES_EDIT
        )
        record = await virtual_table_repo.get_record(
            self.db,
            record_id,
            table_id=table.id,
            organization_id=ctx.organization_id,
            for_update=True,
        )
        if record is None:
            raise NotFoundError(message="Record not found", details={"record_id": record_id})
        key = str(column_id)
        meta = (record.cell_meta or {}).get(key)
        if meta is None or meta.get("state") != "needs_review":
            raise ConflictError(
                message="This cell does not wait on a review any more",
                details={"record_id": str(record_id), "column_id": key},
            )
        if record.revision != revision or meta.get("run_id") != (
            None if run_id is None else str(run_id)
        ):
            raise ConflictError(
                message="The record changed since you looked; read the answer again",
                details={
                    "record_id": str(record_id),
                    "column_id": key,
                    "current_revision": record.revision,
                },
            )
        await fill_repo.mark_cell_filled(self.db, record, key)
        (read,) = await read_through(
            self.db, ctx, await self._columns(table), [RecordRead.model_validate(record)]
        )
        return read

    async def fill_status(self, ctx: AuthContext, table_id: UUID, column_id: UUID) -> FillStatus:
        """The column's latest fill, running or finished, for anyone who may read the table."""
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        fill = await fill_repo.latest(
            self.db, organization_id=ctx.organization_id, table_id=table.id, column_id=column_id
        )
        return FillStatus(fill=None if fill is None else _read(fill))


class _Turn(enum.Enum):
    SKIPPED = "skipped"
    ENDED = "ended"


@dataclass(frozen=True)
class _Cell:
    """One cell the worker is about to fill, and what it read to ask for it."""

    ctx: AuthContext
    fill_id: UUID
    table_id: UUID
    agent_id: UUID
    column: ColumnDef
    record_id: UUID
    before: JsonValue
    prompt: str
    review_when_unsure: bool
    inputs: dict[str, JsonValue]
    """The cells the prompt was built from, by column id, as they were when it was asked."""
    shown: dict[str, JsonValue]
    """The read columns as the prompt showed them, by column id. Shown again with the
    columns as they are when the answer is settled, a change that leaves this
    record's own cells as they were still tells: a formula redefined, a linked
    record's value, a select option renamed (Codex on #3959)."""
    reads: tuple[UUID, ...]
    """The columns the prompt shows, to show them again when the answer is settled."""
    choices: tuple[tuple[str, str], ...]
    """The filled column's live options as asked: renamed since, the label the agent
    chose may name another option, or one that now means something else (#3959 review)."""
    last_try: bool
    """Whether this is the cell's last answer allowed to be set aside for changed inputs."""


@dataclass(frozen=True)
class _Answered:
    run_id: UUID | None = None
    status: RunStatus | None = None
    cost: Decimal = Decimal(0)
    answer: dict[str, JsonValue] | None = None
    failure: str | None = None


class ColumnFiller(RecordOperations):
    """The worker's half: take the next cell of a fill, then write what the agent said."""

    async def next_cell(self, payload: FillColumn) -> _Cell | _Turn:
        """The fill's next cell to ask the agent for, after checking it may still run.

        Ends the fill - done, or stopped with its reason - when the table, the column
        or its agent changed, or the day's cells are spent. Skips a record that is
        gone, whose cell a person has since written, or whose runner may no longer
        reach the table or run the agent: one person losing access stops nobody else's
        cells.
        """
        fill = await fill_repo.get(
            self.db, payload.fill_id, organization_id=payload.organization_id, for_update=True
        )
        if fill is None or fill.state != FillState.RUNNING.value:
            return _Turn.ENDED
        table = await virtual_table_repo.get_table(
            self.db, fill.table_id, organization_id=fill.organization_id
        )
        if table is None or table.archived_at is not None:
            return self._stop(fill, FillStop.CHANGED)
        columns = await self._columns(table)
        by_id = {column.id: column for column in columns}
        column = by_id.get(fill.column_id)
        settings = None if column is None or column.archived else column.fill
        if column is None or settings is None or settings.agent_id != fill.agent_id:
            return self._stop(fill, FillStop.CHANGED)
        queued = fill_repo.pending_cells(fill)
        if not queued:
            await _end_and_tell(self.db, fill, None)
            return _Turn.ENDED
        entry = queued[0]
        runner = entry.runner
        ctx = None if runner is None else await self._context(fill.organization_id, runner)
        if ctx is None or not await self._reaches(ctx, table.id, fill.agent_id):
            return self._skip(fill)
        record = await virtual_table_repo.get_record(
            self.db, entry.record_id, table_id=table.id, organization_id=fill.organization_id
        )
        key = str(column.id)
        if record is None:
            return self._skip(fill)
        # A refill replaces only what the cell held when it was asked for: a person
        # who wrote it since keeps their value (#3959 review).
        consent = entry.refill and fill_repo.fingerprint(record.values.get(key)) == entry.seen
        if not takes(record, key, refill=consent):
            return self._skip(fill)
        if not await fill_repo.reserve_cell(
            self.db,
            organization_id=fill.organization_id,
            table_id=table.id,
            limit=CELLS_PER_DAY,
            window=_DAY,
        ):
            await _end_and_tell(self.db, fill, FillStop.LIMIT)
            return _Turn.ENDED
        fill_repo.mark_asked(fill)
        shown = await self._read_through(ctx, table, RecordRead.model_validate(record))
        reads = [by_id[read] for read in settings.reads if read in by_id]
        reached = reach(columns, settings.reads)
        return _Cell(
            ctx=ctx,
            fill_id=fill.id,
            table_id=table.id,
            agent_id=fill.agent_id,
            column=column,
            record_id=record.id,
            before=record.values.get(key),
            prompt=fill_prompt(settings.instruction, column, shown, reads),
            review_when_unsure=settings.review_when_unsure,
            # Every stored cell the read columns are worked out from, as the refill
            # on change follows them: a formula's value is never stored, so its
            # own cell would compare equal however its inputs changed.
            inputs={str(read): record.values.get(str(read)) for read in reached.columns},
            shown=_read_values(shown, reads),
            reads=tuple(read.id for read in reads),
            choices=_choices(column),
            last_try=entry.tries + 1 >= MAX_TRIES,
        )

    async def _context(self, organization_id: UUID, runner: Runner) -> AuthContext | None:
        return await runner_context(self.db, organization_id, runner)

    async def _reaches(self, ctx: AuthContext, table_id: UUID, agent_id: UUID) -> bool:
        """Whether `ctx` may still edit the table and run the agent."""
        try:
            await self._load_table(ctx, table_id, Perm.TABLES_EDIT)
        except NotFoundError:
            return False
        return await _may_run(self.db, ctx, agent_id)

    @staticmethod
    def _skip(fill: TableColumnFill) -> _Turn:
        fill_repo.drop_first(fill)
        fill.skipped += 1
        return _Turn.SKIPPED

    async def settle(self, cell: _Cell, answered: _Answered) -> None:
        """Write what the agent answered into the cell, and take it off the queue.

        A fill stopped meanwhile writes nothing and keeps the cell queued; a run its
        budget refused stops the fill the same way. Locks are taken in the order a
        record edit takes them when its write queues a refill: the table shared, then
        storage, then the fill and the record; a schema change holds the table first
        too, so neither waits on the other in the opposite order (Codex on #3959).
        A cell a person changed while
        the agent worked is left as they wrote it, and a record whose read cells
        changed meanwhile stays first in the queue, to be asked again from what it
        holds now: the change's own refill finds it already queued (Codex on #3959).
        """
        table = await virtual_table_repo.get_table(
            self.db, cell.table_id, organization_id=cell.ctx.organization_id, for_share=True
        )
        await quotas.lock_storage(self.db, cell.ctx)
        fill = await fill_repo.get(
            self.db, cell.fill_id, organization_id=cell.ctx.organization_id, for_update=True
        )
        if fill is None:
            return
        fill.cost_usd += answered.cost
        fill_repo.answered(fill, cell.record_id)
        if fill.state != FillState.RUNNING.value:
            return
        if answered.status is RunStatus.BUDGET_EXCEEDED:
            await _end_and_tell(self.db, fill, FillStop.BUDGET)
            return
        pending = fill_repo.pending_ids(fill)
        if not pending or pending[0] != cell.record_id:
            return
        state = await self._write_cell(cell, answered, table)
        if state == "inputs_changed":
            # Asked again from what it holds now, behind the records already waiting.
            fill_repo.requeue_first(fill)
            return
        fill_repo.drop_first(fill)
        if state is None:
            fill.skipped += 1
        elif state == "filled":
            fill.filled += 1
        elif state == "needs_review":
            fill.review += 1
        else:
            fill.failed += 1

    async def _write_cell(
        self, cell: _Cell, answered: _Answered, table: VirtualTable | None
    ) -> Literal["filled", "needs_review", "failed", "inputs_changed"] | None:
        """The cell's new state, written with its value; `None` when a person got there first.

        `inputs_changed`, writing nothing, when a cell the answer was worked out from
        holds something else now - one of the record's own, a value a lookup or
        rollup read from a linked record, a formula since redefined, or a select
        option since renamed: the prompt it answered would read differently now
        (Codex on #3959). The same when the filled column's own options changed, so
        the label the agent chose would resolve against what it no longer means. On
        the cell's last try it fails instead, saying why (#3959 review).
        """
        record = await virtual_table_repo.get_record(
            self.db,
            cell.record_id,
            table_id=cell.table_id,
            organization_id=cell.ctx.organization_id,
            for_update=True,
        )
        key = str(cell.column.id)
        if record is None or record.values.get(key) != cell.before:
            return None
        column = cell.column
        changed = any(record.values.get(read) != value for read, value in cell.inputs.items())
        if not changed and table is not None:
            by_id = {item.id: item for item in await self._columns(table)}
            current = by_id.get(cell.column.id)
            changed = (
                current is None
                or current.type != cell.column.type
                or _choices(current) != cell.choices
            )
            column = current or column
            if not changed and cell.reads:
                reads = [by_id[read] for read in cell.reads if read in by_id]
                now = await self._read_through(cell.ctx, table, RecordRead.model_validate(record))
                changed = _read_values(now, reads) != cell.shown
        if changed and not cell.last_try:
            return "inputs_changed"
        note: str | None = answered.failure
        value: Scalar = None
        sources: list[CellSource] = []
        state: Literal["filled", "needs_review", "failed"] = "failed"
        if changed:
            note = (
                "What this record's cell is worked out from kept changing while the agent "
                "answered; start the fill again to ask once more"
            )
        if note is None and answered.status is not RunStatus.COMPLETED:
            note = "The agent did not finish"
        if note is None:
            try:
                answer = _Answer.model_validate(answered.answer or {})
                value = _cell_value(column, answer.value)
            except PydanticValidationError:
                note = "The agent's answer was not a value of this column"
            except ValueError as problem:
                note = str(problem)
            else:
                sources = _sources(answer)
                note = answer.note.strip() if answer.note and answer.note.strip() else None
                unsure = answer.unsure or value is None
                state = "needs_review" if unsure and cell.review_when_unsure else "filled"
                if value is None and state == "filled":
                    state, note = "failed", note or "The agent found no value"
        previous = (record.cell_meta or {}).get(key)
        authored = _authored(previous)
        if state != "failed" and value is not None:
            try:
                async with self.db.begin_nested():
                    with from_agent(cell.agent_id), filling(cell.fill_id):
                        await self.update_record_cells(
                            cell.ctx, cell.table_id, cell.record_id, {key: value}
                        )
            except AppException as refused:
                state, note = "failed", refused.message
            else:
                authored = True
        record = await virtual_table_repo.get_record(
            self.db,
            cell.record_id,
            table_id=cell.table_id,
            organization_id=cell.ctx.organization_id,
            for_update=True,
        )
        if record is not None:
            # The value's author changes only with a write that landed: an attempt
            # that failed, or found nothing, leaves a person's value theirs, so no
            # later write-triggered refill may take it (#3959 review).
            meta = CellMeta(
                state=state,
                authored=authored,
                agent_id=cell.agent_id,
                run_id=answered.run_id,
                fill_id=cell.fill_id,
                sources=sources,
                note=None if note is None else note[:_NOTE],
                filled_at=datetime.now(UTC),
            )
            dumped = meta.model_dump(mode="json")
            # Its sources and note count against the organization's table storage like
            # its values (#3959 review); past the ceiling the cell keeps only its state.
            if not await quotas.storage_has_room(
                self.db, cell.ctx, len(json.dumps(dumped).encode())
            ):
                dumped = meta.model_copy(update={"sources": [], "note": None}).model_dump(
                    mode="json"
                )
            record.cell_meta = {**(record.cell_meta or {}), key: dumped}
            await self.db.flush()
        return state

    @staticmethod
    def _stop(fill: TableColumnFill, reason: FillStop) -> _Turn:
        _end(fill, reason)
        return _Turn.ENDED

    async def continue_later(self, payload: FillColumn) -> None:
        """Queue the next batch of a fill still running with cells left."""
        fill = await fill_repo.get(
            self.db, payload.fill_id, organization_id=payload.organization_id
        )
        if fill is None or fill.state != FillState.RUNNING.value:
            return
        key = f"fill-column:{fill.id}"
        await enqueue(
            self.db,
            FILL_COLUMN,
            payload,
            organization_id=payload.organization_id,
            dedupe_key=key,
            concurrency_key=_lane(payload.organization_id),
        )


async def _ask(cell: _Cell) -> _Answered:
    """Run the agent for one cell, in a session of its own: a run commits as it goes.

    The run quotes others: what other editors wrote reaches the model as the row,
    and they read the cell it answers, so it is offered none of the runner's own
    readers and its platform writes wait for the runner.
    """
    from app.services.agent_runner import AgentRunnerService

    structured: list[dict[str, JsonValue]] = []
    opened: list[UUID] = []

    async def started(run: AgentRun) -> None:
        opened.append(run.id)

    try:
        async with get_worker_db_context() as db:
            _text, run = await AgentRunnerService(db).execute(
                cell.ctx,
                cell.agent_id,
                cell.prompt,
                surface=RunSurface.TABLE,
                output_schema=answer_schema(cell.column),
                structured=structured,
                # The row is anyone's who may edit the table, and so is the cell the
                # answer lands in: none of the runner's own reads, and no write
                # without them.
                quotes_others=True,
                started=started,
            )
    except asyncio.CancelledError:
        # A fill books cost only as a cell settles, which a cancelled job never
        # reaches; the cell stays queued for the next job, so its run's spend is
        # booked here or not at all (Codex on #3959).
        if opened:
            try:
                await asyncio.shield(_book_interrupted(cell, opened[0]))
            except Exception:
                logger.exception(
                    "table_fill_interrupted_cost_lost", extra={"fill_id": str(cell.fill_id)}
                )
        raise
    except AppException as refused:
        return await _failed(cell, opened, refused.message)
    except Exception as exc:
        logger.exception("table_fill_run_failed", extra={"fill_id": str(cell.fill_id)})
        return await _failed(cell, opened, run_failure_summary(exc))
    return _Answered(
        run_id=run.id,
        status=RunStatus(run.status),
        cost=run.cost_usd,
        answer=structured[-1] if structured else None,
    )


async def _book_interrupted(cell: _Cell, run_id: UUID) -> None:
    """Add what an interrupted run spent to its fill, and mark its cell asked no more."""
    async with get_worker_db_context() as db:
        run = await agent_run_repo.get_run(db, run_id, organization_id=cell.ctx.organization_id)
        fill = await fill_repo.get(
            db, cell.fill_id, organization_id=cell.ctx.organization_id, for_update=True
        )
        if run is None or fill is None:
            return
        fill.cost_usd += run.cost_usd
        fill_repo.answered(fill, cell.record_id)


async def _failed(cell: _Cell, opened: list[UUID], failure: str) -> _Answered:
    """A failed cell, with the run it started and what that run spent before failing.

    The runner records a run that fails once started, with its spend, in its own
    terminal transaction; the fill counts that spend and the cell links the run
    (#3959 review). A refusal before any run started costs nothing.
    """
    if not opened:
        return _Answered(failure=failure)
    async with get_worker_db_context() as db:
        run = await agent_run_repo.get_run(db, opened[0], organization_id=cell.ctx.organization_id)
    return _Answered(
        run_id=opened[0],
        status=None if run is None else RunStatus(run.status),
        cost=Decimal(0) if run is None else run.cost_usd,
        failure=failure,
    )


async def fill_batch(payload: FillColumn) -> None:
    """Fill up to `CELLS_PER_JOB` cells of a fill, each in its own transactions, then queue
    the next batch if cells are left. Each cell is taken under the fill's lock, asked for
    without it - so *Stop* never waits on a model - and written under it again."""
    started = time.monotonic()
    for _ in range(CELLS_PER_JOB):
        if time.monotonic() - started >= JOB_SECONDS:
            break
        async with get_worker_db_context() as db:
            turn = await ColumnFiller(db).next_cell(payload)
        if turn is _Turn.ENDED:
            return
        if turn is _Turn.SKIPPED:
            continue
        answered = await _ask(turn)
        async with get_worker_db_context() as db:
            await ColumnFiller(db).settle(turn, answered)
    async with get_worker_db_context() as db:
        await ColumnFiller(db).continue_later(payload)


async def settle_lost_batch(payload: FillColumn) -> None:
    """Stop a fill whose batch job ended for good, so it is not shown running forever.

    The cells it wrote stay; the ones left are not tried again until someone fills
    the column again (#3959 review).
    """
    async with get_worker_db_context() as db:
        fill = await fill_repo.get(
            db, payload.fill_id, organization_id=payload.organization_id, for_update=True
        )
        if fill is None or fill.state != FillState.RUNNING.value:
            return
        # A batch replaced by a newer one is cancelled, and settled like a dead one;
        # the successor still runs the fill's cells, so it must not be stopped
        # under it (#3959 review). Ending this job, the worker no longer counts it.
        if await background_job_repo.active_for_dedupe_key(db, f"fill-column:{fill.id}"):
            return
        await _end_and_tell(db, fill, FillStop.FAILED)
