"""Fills of table columns by an agent (#3900): their queue, progress and cost."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.table_column_fill import FillState, TableColumnFill
from app.db.models.virtual_table import VirtualTableRecord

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
    """
    await db.execute(
        delete(TableColumnFill).where(
            TableColumnFill.organization_id == organization_id,
            TableColumnFill.column_id == column_id,
            TableColumnFill.id != keep,
            TableColumnFill.state != FillState.RUNNING.value,
            TableColumnFill.filled + TableColumnFill.review + TableColumnFill.failed == 0,
            TableColumnFill.cost_usd == 0,
        )
    )


async def cells_since(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, since: datetime
) -> int:
    """How many cells the table's fills started since `since` have worked on."""
    result = await db.execute(
        select(
            func.coalesce(
                func.sum(TableColumnFill.filled + TableColumnFill.review + TableColumnFill.failed),
                0,
            )
        ).where(
            TableColumnFill.organization_id == organization_id,
            TableColumnFill.table_id == table_id,
            TableColumnFill.created_at >= since,
        )
    )
    return int(result.scalar_one())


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
    """The agent's average cost over its latest completed runs; `None` when it has none."""
    recent = (
        select(AgentRun.cost_usd)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.agent_id == agent_id,
            AgentRun.status == RunStatus.COMPLETED.value,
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


async def records_to_fill(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    key: str,
    refill: bool,
    limit: int,
) -> tuple[list[UUID], int]:
    """The first `limit` records whose cell under `key` a fill takes, oldest first, and how
    many there are in all. Every record for a refill; otherwise those whose cell is empty."""
    where = and_(
        VirtualTableRecord.organization_id == organization_id,
        VirtualTableRecord.table_id == table_id,
        *(() if refill else (_cell_empty(key),)),
    )
    ids = (
        await db.execute(
            select(VirtualTableRecord.id)
            .where(where)
            .order_by(VirtualTableRecord.created_at, VirtualTableRecord.id)
            .limit(limit)
        )
    ).scalars()
    total = (
        await db.execute(select(func.count()).select_from(VirtualTableRecord).where(where))
    ).scalar_one()
    return list(ids), int(total)


def pending_ids(fill: TableColumnFill) -> list[UUID]:
    return [UUID(entry["record"]) for entry in fill.pending]


def pending_cells(fill: TableColumnFill) -> list[tuple[UUID, Runner | None]]:
    """The queued records in order, each with who it is asked as; `None` for nobody left."""
    return [
        (
            UUID(entry["record"]),
            None
            if entry["user"] is None
            else Runner(UUID(entry["user"]), None if entry["key"] is None else UUID(entry["key"])),
        )
        for entry in fill.pending
    ]


def drop_first(fill: TableColumnFill) -> None:
    fill.pending = fill.pending[1:]


def queue(fill: TableColumnFill, record_ids: Sequence[UUID], *, runner: Runner, cap: int) -> int:
    """Add the records not yet queued, up to `cap` cells over the fill's life; how many.

    The cap counts every cell the fill took on, settled ones too, so records written
    while it runs cannot keep replenishing it (Codex on #3959). A record already
    queued keeps its place and is now asked as `runner`: the latest write or start
    that wanted it decides whose access answers it.
    """
    entry = {
        "user": str(runner.user_id),
        "key": None if runner.api_key_id is None else str(runner.api_key_id),
    }
    wanted = {str(item) for item in record_ids}
    queued = [{**cell, **entry} if cell["record"] in wanted else cell for cell in fill.pending]
    known = {cell["record"] for cell in queued}
    added = [str(item) for item in record_ids if str(item) not in known][: max(cap - fill.total, 0)]
    fill.pending = [*queued, *({"record": record, **entry} for record in added)]
    fill.total += len(added)
    return len(added)
