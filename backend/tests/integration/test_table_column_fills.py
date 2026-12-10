"""An agent filling a table column on the real database (#3900).

The model call is stood in for; everything around it is real: the schema stamping who
the fill runs as, the queue on the fill row and its job, the cell written as the agent
with its sources, a person's edit taking the cell back, and the fill stopping for a
member who left.
"""

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, func, select

from app.core.exceptions import NotFoundError
from app.db.models.agent_run import RunStatus
from app.db.models.background_job import BackgroundJob
from app.db.models.organization import OrganizationMember
from app.repositories import table_column_fill_repo as fill_repo
from app.schemas.virtual_table import (
    ColumnInput,
    FillStart,
    RecordCreate,
    RecordQuery,
    RecordUpdate,
    SchemaUpdate,
    TableRead,
)
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.fills import ColumnFiller, _Answered, _Cell, _Turn
from app.worker.jobs import FillColumn
from tests.integration.virtual_table_support import cid, ctx_for, make_org, make_user, orders_table

pytestmark = pytest.mark.anyio

AGENT = uuid.uuid4()


@pytest.fixture(autouse=True)
def runnable(monkeypatch) -> AsyncMock:
    mock = AsyncMock()
    monkeypatch.setattr("app.services.agent_registry.AgentRegistryService.get_runnable_spec", mock)
    return mock


def _with_fill(table: TableRead, **fill: object) -> list[ColumnInput]:
    reads = [uuid.UUID(cid(table, "Customer"))]
    return [
        ColumnInput.model_validate(
            {
                **item.model_dump(mode="json", exclude={"revision"}),
                **(
                    {
                        "fill": {
                            "agent_id": str(AGENT),
                            "instruction": "How many units do they usually order?",
                            "reads": [str(read) for read in reads],
                            **fill,
                        }
                    }
                    if item.label == "Quantity"
                    else {}
                ),
            }
        )
        for item in table.columns
    ]


async def _leads(db, **fill: object):
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    table = await service.update_schema(
        ctx,
        table.id,
        SchemaUpdate(expected_version=table.schema_version, columns=_with_fill(table, **fill)),
    )
    return ctx, service, table


def _answer(value: object) -> _Answered:
    return _Answered(
        run_id=uuid.uuid4(),
        status=RunStatus.COMPLETED,
        cost=Decimal("0.02"),
        answer={
            "value": value,
            "unsure": False,
            "sources": [{"title": "Their site", "url": "https://acme.example"}],
        },
    )


async def _jobs(db, fill_id: uuid.UUID) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(BackgroundJob)
            .where(
                BackgroundJob.kind == "fill-column",
                BackgroundJob.payload["fill_id"].astext == str(fill_id),
            )
        )
    ).scalar_one()


async def test_a_fill_runs_as_its_member_writes_as_the_agent_and_a_person_takes_it_back(db):
    ctx, service, table = await _leads(db)
    quantity = cid(table, "Quantity")
    settings = next(item for item in table.columns if item.label == "Quantity").fill
    assert settings is not None and settings.configured_by == ctx.user_id
    record = (
        await service.create_record(
            ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Acme"})
        )
    ).record
    await service.create_record(ctx, table.id, RecordCreate(values={quantity: 5}))

    estimate = (
        await service.start_fill(ctx, table.id, uuid.UUID(quantity), FillStart(dry_run=True))
    ).estimate
    assert (estimate.cells, estimate.more, estimate.basis) == (1, 0, "none")
    started = await service.start_fill(ctx, table.id, uuid.UUID(quantity), FillStart())
    assert started.fill is not None and started.fill.queued == 1
    assert await _jobs(db, started.fill.id) == 1

    payload = FillColumn(organization_id=ctx.organization_id, fill_id=started.fill.id)
    filler = ColumnFiller(db)
    cell = await filler.next_cell(payload)
    assert isinstance(cell, _Cell) and "Customer: Acme" in cell.prompt
    await filler.settle(cell, _answer(12))

    filled = await service.get_record(ctx, table.id, record.id)
    assert filled.values[quantity] == 12
    assert filled.updated_source is not None and filled.updated_source.kind == "agent"
    meta = filled.cell_meta[quantity]
    assert (meta.state, meta.sources[0].url) == ("filled", "https://acme.example")
    listed = await service.list_records(ctx, table.id, RecordQuery(columns=[uuid.UUID(quantity)]))
    assert next(item for item in listed.items if item.id == record.id).cell_meta[quantity]

    assert await filler.next_cell(payload) is _Turn.ENDED
    status = (await service.fill_status(ctx, table.id, uuid.UUID(quantity))).fill
    assert status is not None
    assert (status.state, status.filled, status.cost_usd) == ("done", 1, Decimal("0.02"))
    again = (
        await service.start_fill(ctx, table.id, uuid.UUID(quantity), FillStart(dry_run=True))
    ).estimate
    assert (again.basis, again.per_cell_usd) == ("column", Decimal("0.020000"))

    edited = await service.update_record(
        ctx,
        table.id,
        record.id,
        RecordUpdate(expected_revision=filled.revision, values={quantity: 40}),
    )
    assert edited.record.cell_meta == {}


async def test_new_records_join_one_running_fill_and_a_member_who_left_stops_it(db):
    ctx, service, table = await _leads(db, when_added=True)
    quantity = uuid.UUID(cid(table, "Quantity"))
    for name in ("Acme", "Globex"):
        await service.create_record(
            ctx, table.id, RecordCreate(values={cid(table, "Customer"): name})
        )

    fill = await fill_repo.latest(
        db, organization_id=ctx.organization_id, table_id=table.id, column_id=quantity
    )
    assert fill is not None and fill.trigger == "added" and len(fill.pending) == 2
    assert await _jobs(db, fill.id) == 1

    await db.execute(
        delete(OrganizationMember).where(
            OrganizationMember.organization_id == ctx.organization_id,
            OrganizationMember.user_id == ctx.user_id,
        )
    )
    turn = await ColumnFiller(db).next_cell(
        FillColumn(organization_id=ctx.organization_id, fill_id=fill.id)
    )
    assert turn is _Turn.ENDED
    # The worker's context commits the stop; flushed here so the refresh reads it back.
    await db.flush()
    await db.refresh(fill)
    assert (fill.state, fill.stop_reason, len(fill.pending)) == ("stopped", "access", 2)


async def test_a_changed_instruction_stops_the_fill_and_its_answer_is_not_written(db):
    """Codex on #3959: the same member rewording a fill must not take an old answer."""
    ctx, service, table = await _leads(db)
    quantity = cid(table, "Quantity")
    record = (
        await service.create_record(
            ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Acme"})
        )
    ).record
    started = await service.start_fill(ctx, table.id, uuid.UUID(quantity), FillStart())
    assert started.fill is not None
    filler = ColumnFiller(db)
    cell = await filler.next_cell(
        FillColumn(organization_id=ctx.organization_id, fill_id=started.fill.id)
    )
    assert isinstance(cell, _Cell)

    current = await service.describe_table(ctx, table.id)
    await service.update_schema(
        ctx,
        table.id,
        SchemaUpdate(
            expected_version=current.schema_version,
            columns=_with_fill(current, instruction="How many people work there?"),
        ),
    )
    await filler.settle(cell, _answer(12))

    fill = await fill_repo.get(db, started.fill.id, organization_id=ctx.organization_id)
    assert fill is not None and (fill.state, fill.stop_reason) == ("stopped", "changed")
    assert quantity not in (await service.get_record(ctx, table.id, record.id)).values


async def test_another_organization_reaches_no_fill(db):
    ctx, service, table = await _leads(db)
    stranger = await make_user(db)
    elsewhere = ctx_for(stranger, await make_org(db, owner=stranger))
    quantity = uuid.UUID(cid(table, "Quantity"))

    with pytest.raises(NotFoundError):
        await service.fill_status(elsewhere, table.id, quantity)
    with pytest.raises(NotFoundError):
        await service.start_fill(elsewhere, table.id, quantity, FillStart(dry_run=True))
    assert (await service.fill_status(ctx, table.id, quantity)).fill is None
    assert (
        await fill_repo.cells_since(
            db,
            organization_id=elsewhere.organization_id,
            table_id=table.id,
            since=table.created_at,
        )
        == 0
    )
    assert (
        await fill_repo.agent_average_cost(db, organization_id=ctx.organization_id, agent_id=AGENT)
        is None
    )
