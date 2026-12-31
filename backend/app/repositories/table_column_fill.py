"""Fills of table columns by an agent (#3900): their queue, progress and cost."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, DateTime, and_, cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.table_column_fill import FillState, TableColumnFill, TableFillAttempt
from app.db.models.virtual_table import VirtualTableRecord
from app.repositories.agent_run import platform_work

_AGENT_RUNS_SAMPLED = 50
"""How many of an agent's latest completed runs its average cost is taken over."""


@dataclass(frozen=True)
class Runner:
    """Who a queued cell is asked as: the member, through the key they wrote with if any."""

    user_id: UUID
    api_key_id: UUID | None = None


async def get(
    db: AsyncSession, fill_id: UUID, *, organization_id: UUID, for_update: bool = False
) -> TableColumnFill | None:
    query = select(TableColumnFill).where(
        TableColumnFill.id == fill_id, TableColumnFill.organization_id == organization_id
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(query)).scalar_one_or_none()


async def latest(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, column_id: UUID
) -> TableColumnFill | None:
    """The column's most recent fill, running or not."""
    result = await db.execute(
        select(TableColumnFill)
        .where(
            TableColumnFill.organization_id == organization_id,
            TableColumnFill.table_id == table_id,
            TableColumnFill.column_id == column_id,
        )
        .order_by(TableColumnFill.created_at.desc(), TableColumnFill.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def running(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    column_id: UUID,
    agent_id: UUID,
    runs_as_user_id: UUID,
    started_by: UUID | None,
    trigger: str,
) -> TableColumnFill:
    """The column's running fill, locked: the one there is, or a new one with nothing queued.

    An insert that yields to the running fill's unique index rather than failing, so two
    writes that both find no fill running end up queueing into the same one.
    """
    await db.execute(
        insert(TableColumnFill)
        .values(
            id=uuid4(),
            organization_id=organization_id,
            table_id=table_id,
            column_id=column_id,
            agent_id=agent_id,
            runs_as_user_id=runs_as_user_id,
            started_by=started_by,
            trigger=trigger,
            refill=False,
            state=FillState.RUNNING.value,
            pending=[],
            total=0,
            filled=0,
            review=0,
            failed=0,
            skipped=0,
            cost_usd=Decimal(0),
        )
        .on_conflict_do_nothing(
            index_elements=[TableColumnFill.column_id],
            index_where=TableColumnFill.state == FillState.RUNNING.value,
        )
    )
    result = await db.execute(
        select(TableColumnFill)
        .where(
            TableColumnFill.organization_id == organization_id,
            TableColumnFill.column_id == column_id,
            TableColumnFill.state == FillState.RUNNING.value,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def drop_empty_ended(
    db: AsyncSession, *, organization_id: UUID, column_id: UUID, keep: UUID
) -> None:
    """Delete the column's ended fills that settled no cell and cost nothing, but `keep`.

    What a start stopped at once leaves: no result, no cost, nothing an estimate
    reads. Without this a loop of start and stop grows the history a row a turn.
    A fill whose first queued cell is still out with the agent is kept: its
    answer has yet to book what it cost (Codex on #3959).
    """
    await db.execute(
        delete(TableColumnFill).where(
            TableColumnFill.organization_id == organization_id,
            TableColumnFill.column_id == column_id,
            TableColumnFill.id != keep,
            TableColumnFill.state != FillState.RUNNING.value,
            TableColumnFill.filled + TableColumnFill.review + TableColumnFill.failed == 0,
            TableColumnFill.cost_usd == 0,
            func.coalesce(TableColumnFill.pending[(0, "asked")].as_boolean(), False).is_(False),
        )
    )


async def reserve_cell(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, limit: int, window: timedelta
) -> bool:
    """Take one of the table's `limit` cells for `window`; `False` when none is left.

    Under a lock per table, held to the caller's commit: two fills of one table
    take places one after the other, so neither passes the last place on a count
    the other is about to change (#3959 review). Places older than `window` are
    dropped as this writes, so the ledger stays a day long.
    """
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"table-fill-day:{table_id}", 0)))
    )
    now = datetime.now(UTC)
    await db.execute(
        delete(TableFillAttempt).where(
            TableFillAttempt.table_id == table_id, TableFillAttempt.created_at < now - window
        )
    )
    used = (
        await db.execute(
            select(func.count())
            .select_from(TableFillAttempt)
            .where(
                TableFillAttempt.organization_id == organization_id,
                TableFillAttempt.table_id == table_id,
            )
        )
    ).scalar_one()
    if used >= limit:
        return False
    db.add(TableFillAttempt(organization_id=organization_id, table_id=table_id, created_at=now))
    await db.flush()
    return True


async def last_refill_start(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, column_id: UUID
) -> datetime | None:
    """When the column's latest refill began - the first of a chain of fills that each
    took the rest of it; `None` when it has had none."""
    return (
        await db.execute(
            select(func.coalesce(TableColumnFill.refill_from, TableColumnFill.created_at))
            .where(
                TableColumnFill.organization_id == organization_id,
                TableColumnFill.table_id == table_id,
                TableColumnFill.column_id == column_id,
                TableColumnFill.refill.is_(True),
            )
            .order_by(TableColumnFill.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def column_cost(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, column_id: UUID
) -> tuple[Decimal, int]:
    """What the column's fills have cost so far, and over how many cells."""
    result = await db.execute(
        select(
            func.coalesce(func.sum(TableColumnFill.cost_usd), 0),
            func.coalesce(
                func.sum(TableColumnFill.filled + TableColumnFill.review + TableColumnFill.failed),
                0,
            ),
        ).where(
            TableColumnFill.organization_id == organization_id,
            TableColumnFill.table_id == table_id,
            TableColumnFill.column_id == column_id,
        )
    )
    cost, cells = result.one()
    return Decimal(cost), int(cells)


async def agent_average_cost(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID
) -> Decimal | None:
    """The agent's average cost over its latest completed runs; `None` when it has none.

    The platform's own work is not among them: a cell costs what the agent's work costs.
    """
    recent = (
        select(AgentRun.cost_usd)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.agent_id == agent_id,
            AgentRun.status == RunStatus.COMPLETED.value,
            ~platform_work(),
        )
        .order_by(AgentRun.created_at.desc())
        .limit(_AGENT_RUNS_SAMPLED)
        .subquery()
    )
    average = (await db.execute(select(func.avg(recent.c.cost_usd)))).scalar_one()
    return None if average is None else Decimal(average)


def _cell_empty(key: str) -> ColumnElement[bool]:
    """A cell missing, JSON `null` or an empty string."""
    cell = VirtualTableRecord.values[key].astext
    return or_(cell.is_(None), cell == "")


def _tried(key: str) -> ColumnElement[bool]:
    """Whether a fill has written the cell's meta: filled it, or tried and failed."""
    return func.coalesce(VirtualTableRecord.cell_meta.has_key(key), False)


REVIEW_STATES = ("needs_review", "failed")
"""The fill states a person is asked to look at: an unsure answer, and a cell left empty."""


async def cells_to_review(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, key: str, skip: int, limit: int
) -> list[VirtualTableRecord]:
    """The records whose cell under `key` waits on a person, unsure ones first, then oldest."""
    state = VirtualTableRecord.cell_meta[key]["state"].astext
    rows = await db.execute(
        select(VirtualTableRecord)
        .where(
            VirtualTableRecord.organization_id == organization_id,
            VirtualTableRecord.table_id == table_id,
            state.in_(REVIEW_STATES),
        )
        .order_by(state.desc(), VirtualTableRecord.created_at, VirtualTableRecord.id)
        .offset(skip)
        .limit(limit)
    )
    return list(rows.scalars())


async def mark_cell_filled(db: AsyncSession, record: VirtualTableRecord, key: str) -> None:
    """Set the fill state of one cell to filled, keeping the rest of its meta and the record."""
    meta = dict((record.cell_meta or {})[key])
    record.cell_meta = {**(record.cell_meta or {}), key: {**meta, "state": "filled"}}
    await db.flush()
    await db.refresh(record)


async def records_to_fill(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    key: str,
    refill: bool,
    limit: int,
    reached_since: datetime | None = None,
) -> tuple[list[UUID], int]:
    """The first `limit` records whose cell under `key` a fill takes, and how many there
    are in all. Every record for a refill; otherwise those whose cell is empty.

    Empty cells no fill has tried come first, so cells that keep failing cannot take
    every place of the next fill too; then oldest record first. `reached_since` keeps
    only the cells no fill has written since then: what a refill begun then left
    over, for the next part to take (#3959 review).
    """
    conditions = [
        VirtualTableRecord.organization_id == organization_id,
        VirtualTableRecord.table_id == table_id,
    ]
    if not refill:
        conditions.append(_cell_empty(key))
    if reached_since is not None:
        written = cast(
            VirtualTableRecord.cell_meta[key]["filled_at"].astext, DateTime(timezone=True)
        )
        conditions.append(or_(~_tried(key), written < reached_since))
    where = and_(*conditions)
    ids = (
        await db.execute(
            select(VirtualTableRecord.id)
            .where(where)
            .order_by(_tried(key), VirtualTableRecord.created_at, VirtualTableRecord.id)
            .limit(limit)
        )
    ).scalars()
    total = (
        await db.execute(select(func.count()).select_from(VirtualTableRecord).where(where))
    ).scalar_one()
    return list(ids), int(total)


def pending_ids(fill: TableColumnFill) -> list[UUID]:
    return [UUID(entry["record"]) for entry in fill.pending]


def fingerprint(value: object) -> str:
    """A short digest of a cell's value, to tell later whether it is still the same."""
    encoded = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()[:32]


@dataclass(frozen=True)
class Pending:
    """One queued record: who it is asked as, and what it may overwrite.

    `refill` is consent to replace whatever the cell held when it was queued, and
    only that: `seen` is the digest of the cell then, so a person who writes the
    cell before the worker reaches it keeps their value (#3959 review). `tries`
    counts the answers set aside because what the record read changed meanwhile.
    """

    record_id: UUID
    runner: Runner | None
    refill: bool = False
    seen: str | None = None
    tries: int = 0


def pending_cells(fill: TableColumnFill) -> list[Pending]:
    """The queued records in order; a runner of `None` is nobody left to ask as."""
    return [
        Pending(
            record_id=UUID(entry["record"]),
            runner=None
            if entry["user"] is None
            else Runner(UUID(entry["user"]), None if entry["key"] is None else UUID(entry["key"])),
            refill=bool(entry.get("refill", False)),
            seen=entry.get("seen"),
            tries=int(entry.get("tries", 0)),
        )
        for entry in fill.pending
    ]


def drop_first(fill: TableColumnFill) -> None:
    fill.pending = fill.pending[1:]


def asked_record(fill: TableColumnFill) -> UUID | None:
    """The record whose cell is with the agent now; none between two cells."""
    if fill.state != FillState.RUNNING or not fill.pending or not fill.pending[0].get("asked"):
        return None
    return UUID(fill.pending[0]["record"])


def mark_asked(fill: TableColumnFill) -> None:
    """Note that the first queued cell went to the agent, until :func:`answered` clears it."""
    first, *rest = fill.pending
    fill.pending = [{**first, "asked": True}, *rest]


def answered(fill: TableColumnFill, record_id: UUID) -> None:
    """Clear the note :func:`mark_asked` left on `record_id`'s cell: its answer is back."""
    fill.pending = [
        {key: value for key, value in cell.items() if key != "asked"}
        if cell["record"] == str(record_id)
        else cell
        for cell in fill.pending
    ]


def requeue_first(fill: TableColumnFill) -> int:
    """Move the first record to the back with one more try counted; its tries now.

    A record whose inputs change faster than the agent answers would otherwise
    stay first and hold up every record behind it (#3959 review).
    """
    first, *rest = fill.pending
    tries = int(first.get("tries", 0)) + 1
    fill.pending = [*rest, {**first, "tries": tries}]
    return tries


def queue(
    fill: TableColumnFill,
    record_ids: Sequence[UUID],
    *,
    runner: Runner,
    cap: int,
    seen: Mapping[UUID, str] | None = None,
) -> int:
    """Add the records not yet queued, up to `cap` cells over the fill's life; how many.

    The cap counts every cell the fill took on, settled ones too, so records written
    while it runs cannot keep replenishing it (Codex on #3959). A record already
    queued keeps its place and is now asked as `runner`: the latest write or start
    that wanted it decides whose access answers it.

    `seen` makes this a refill: each record's digest of the cell as the caller saw
    it, which is what they agreed to replace. Without it a record queued already
    keeps the consent it had; a write never widens a refill's (#3959 review).
    """
    entry: dict[str, Any] = {
        "user": str(runner.user_id),
        "key": None if runner.api_key_id is None else str(runner.api_key_id),
    }

    def consent(record: str) -> dict[str, Any]:
        digest = None if seen is None else seen.get(UUID(record))
        return {} if digest is None else {"refill": True, "seen": digest}

    wanted = {str(item) for item in record_ids}
    queued = [
        {**cell, **entry, **consent(cell["record"])} if cell["record"] in wanted else cell
        for cell in fill.pending
    ]
    known = {cell["record"] for cell in queued}
    added = [str(item) for item in record_ids if str(item) not in known][: max(cap - fill.total, 0)]
    fill.pending = [
        *queued,
        *({"record": record, **entry, "refill": False, **consent(record)} for record in added),
    ]
    fill.total += len(added)
    return len(added)


async def cell_fingerprints(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, key: str, record_ids: Sequence[UUID]
) -> dict[UUID, str]:
    """Each record's digest of its cell under `key`, as it is now."""
    rows = await db.execute(
        select(VirtualTableRecord.id, VirtualTableRecord.values[key]).where(
            VirtualTableRecord.organization_id == organization_id,
            VirtualTableRecord.table_id == table_id,
            VirtualTableRecord.id.in_(record_ids),
        )
    )
    return {record_id: fingerprint(value) for record_id, value in rows.tuples()}
