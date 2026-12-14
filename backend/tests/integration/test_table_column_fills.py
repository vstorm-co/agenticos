"""An agent filling a table column on the real database (#3900).

The model call is stood in for; everything around it is real: the schema stamping who
set the fill up, the queue on the fill row - each cell with who it is asked as - and
its job, the cell written as the agent with its sources, a person's edit taking the
cell back, and a cell skipped for a member who left.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, func, select, text

from app.core.exceptions import AuthorizationError, NotFoundError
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
from tests.integration.virtual_table_support import (
    cid,
    ctx_for,
    make_org,
    make_user,
    orders_table,
)

pytestmark = pytest.mark.anyio

SEEN_RUN = uuid.uuid4()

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
    # #3959 review: a projection left out the cell's value but sent its sources.
    named = await service.list_records(
        ctx, table.id, RecordQuery(columns=[uuid.UUID(cid(table, "Customer"))])
    )
    assert next(item for item in named.items if item.id == record.id).cell_meta == {}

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


async def test_a_fill_s_sources_count_against_table_storage(db, monkeypatch):
    """#3959 review: a fill's sources and note were stored past the organization's
    table storage ceiling and never counted toward it."""
    from app.core.config import settings as app_settings
    from app.repositories import virtual_table_repo
    from app.services.virtual_tables import quotas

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

    # The value itself fits; the room for the sources and note is what has run out.
    monkeypatch.setattr(quotas, "enforce_storage", AsyncMock())
    used = await virtual_table_repo.storage_bytes(db, organization_id=ctx.organization_id)
    monkeypatch.setattr(app_settings, "TABLES_MAX_STORAGE_BYTES_PER_ORGANIZATION", used + 64)
    await filler.settle(cell, _answer(12))

    filled = await service.get_record(ctx, table.id, record.id)
    assert filled.values[quantity] == 12
    meta = filled.cell_meta[quantity]
    assert (meta.state, meta.sources, meta.note) == ("filled", [], None)
    # What the cell's meta holds now counts, so the next write sees it.
    assert await virtual_table_repo.storage_bytes(db, organization_id=ctx.organization_id) > used


async def test_each_new_record_is_asked_as_its_writer_and_one_who_left_is_skipped(db):
    """Codex Security on #3959: a fill never answers one member's write with another's access."""
    ctx, service, table = await _leads(db, when_added=True)
    quantity = uuid.UUID(cid(table, "Quantity"))
    writer = await make_user(db)
    db.add(OrganizationMember(organization_id=ctx.organization_id, user_id=writer.id, role="admin"))
    await db.flush()
    other = replace(ctx, user_id=writer.id, role="admin")
    for who, name in ((ctx, "Acme"), (other, "Globex")):
        await service.create_record(
            who, table.id, RecordCreate(values={cid(table, "Customer"): name})
        )

    fill = await fill_repo.latest(
        db, organization_id=ctx.organization_id, table_id=table.id, column_id=quantity
    )
    assert fill is not None and fill.trigger == "added"
    assert [cell.runner.user_id for cell in fill_repo.pending_cells(fill) if cell.runner] == [
        ctx.user_id,
        writer.id,
    ]
    assert await _jobs(db, fill.id) == 1

    await db.execute(
        delete(OrganizationMember).where(
            OrganizationMember.organization_id == ctx.organization_id,
            OrganizationMember.user_id == writer.id,
        )
    )
    payload = FillColumn(organization_id=ctx.organization_id, fill_id=fill.id)
    filler = ColumnFiller(db)
    cell = await filler.next_cell(payload)
    assert isinstance(cell, _Cell) and cell.ctx.user_id == ctx.user_id
    await filler.settle(cell, _answer(12))
    assert await filler.next_cell(payload) is _Turn.SKIPPED
    assert await filler.next_cell(payload) is _Turn.ENDED
    await db.flush()
    await db.refresh(fill)
    assert (fill.state, fill.filled, fill.skipped, fill.pending) == ("done", 1, 1, [])


async def test_a_write_by_someone_who_may_not_run_the_agent_waits_for_a_start(db, runnable):
    ctx, service, table = await _leads(db, when_added=True)
    quantity = uuid.UUID(cid(table, "Quantity"))
    runnable.side_effect = AuthorizationError(message="You may not run this agent")

    await service.create_record(
        ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Acme"})
    )

    assert (await service.fill_status(ctx, table.id, quantity)).fill is None
    with pytest.raises(AuthorizationError):
        await service.start_fill(ctx, table.id, quantity, FillStart())
    runnable.side_effect = None
    started = await service.start_fill(ctx, table.id, quantity, FillStart())
    assert started.fill is not None and started.fill.queued == 1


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
        await fill_repo.agent_average_cost(db, organization_id=ctx.organization_id, agent_id=AGENT)
        is None
    )


@pytest.mark.security
async def test_a_stop_clears_the_empty_fills_a_start_and_stop_loop_leaves(db):
    from app.db.models.table_column_fill import FillState, TableColumnFill

    ctx, service, table = await _leads(db)
    quantity = uuid.UUID(cid(table, "Quantity"))

    async def started():
        return await fill_repo.running(
            db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            column_id=quantity,
            agent_id=AGENT,
            runs_as_user_id=ctx.user_id,
            started_by=ctx.user_id,
            trigger="manual",
        )

    # One transaction stamps every row alike: older ones are dated back by hand.
    long_ago = datetime.now(UTC) - timedelta(hours=1)
    for _ in range(3):
        empty = await started()
        empty.state, empty.created_at = FillState.STOPPED.value, long_ago
        await db.flush()
    worked = await started()
    worked.state, worked.filled, worked.cost_usd = FillState.DONE.value, 1, Decimal("0.02")
    worked.created_at = long_ago
    await db.flush()
    running = await started()

    await service.stop_fill(ctx, table.id, quantity)

    kept = (
        await db.execute(select(TableColumnFill.id).where(TableColumnFill.column_id == quantity))
    ).scalars()
    # The fill that answered a cell stays for the estimate; the one just stopped, for its status.
    assert set(kept) == {worked.id, running.id}


async def test_a_second_start_joins_the_running_fill_under_a_generic_plan(db):
    """A long-lived connection plans a repeated insert without its values, so the
    conflict target must name the running index without a parameter."""
    ctx, _, table = await _leads(db)
    quantity = uuid.UUID(cid(table, "Quantity"))
    await db.execute(text("SET LOCAL plan_cache_mode = force_generic_plan"))

    fills = [
        await fill_repo.running(
            db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            column_id=quantity,
            agent_id=AGENT,
            runs_as_user_id=ctx.user_id,
            started_by=ctx.user_id,
            trigger="manual",
        )
        for _ in range(6)
    ]

    assert {fill.id for fill in fills} == {fills[0].id}


async def test_a_stopped_fill_with_an_answer_still_out_keeps_its_cost(db):
    """Codex on #3959: fill A stopped mid-call, then B started and stopped, must not
    delete A before its answer books what the call cost."""
    from app.db.models.table_column_fill import TableColumnFill

    ctx, service, table = await _leads(db)
    quantity = uuid.UUID(cid(table, "Quantity"))
    await service.create_record(
        ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Acme"})
    )
    first = await service.start_fill(ctx, table.id, quantity, FillStart())
    assert first.fill is not None
    filler = ColumnFiller(db)
    cell = await filler.next_cell(
        FillColumn(organization_id=ctx.organization_id, fill_id=first.fill.id)
    )
    assert isinstance(cell, _Cell)
    await service.stop_fill(ctx, table.id, quantity)
    second = await service.start_fill(ctx, table.id, quantity, FillStart())
    assert second.fill is not None
    await service.stop_fill(ctx, table.id, quantity)

    await filler.settle(cell, _answer(12))

    fill = await fill_repo.get(db, first.fill.id, organization_id=ctx.organization_id)
    assert fill is not None and fill.cost_usd == Decimal("0.02")
    assert all("asked" not in queued for queued in fill.pending)
    # Its answer back and booked, the next stop may judge it like any other fill.
    third = await service.start_fill(ctx, table.id, quantity, FillStart())
    assert third.fill is not None
    await service.stop_fill(ctx, table.id, quantity)
    kept = set(
        (
            await db.execute(
                select(TableColumnFill.id).where(TableColumnFill.column_id == quantity)
            )
        ).scalars()
    )
    assert first.fill.id in kept and second.fill.id not in kept


async def test_the_day_s_cells_are_taken_one_by_one_and_counted_by_their_own_time(db):
    """#3959 review: two columns of one table read the same count before either wrote,
    and a long fill's cells left the day by the fill's start; places are now taken
    under a lock before the model is called, and each counts from its own time."""
    from app.db.models.table_column_fill import TableFillAttempt

    ctx, _service, table = await _leads(db)
    day = timedelta(hours=24)

    async def take() -> bool:
        return await fill_repo.reserve_cell(
            db, organization_id=ctx.organization_id, table_id=table.id, limit=2, window=day
        )

    assert await take() and await take()
    assert not await take()
    # A place older than the day is dropped as the next is taken.
    await db.execute(
        TableFillAttempt.__table__.update()
        .where(TableFillAttempt.table_id == table.id)
        .values(created_at=datetime.now(UTC) - day - timedelta(minutes=1))
    )
    assert await take()
    assert (
        await db.execute(
            select(func.count())
            .select_from(TableFillAttempt)
            .where(TableFillAttempt.table_id == table.id)
        )
    ).scalar_one() == 1


async def test_the_rest_of_a_refill_takes_only_what_it_did_not_reach(db):
    """#3959 review: a refill of more records than one fill takes chose the same oldest
    records each time; `rest` leaves the ones it already reached."""
    ctx, service, table = await _leads(db)
    quantity = uuid.UUID(cid(table, "Quantity"))
    records = [
        (
            await service.create_record(
                ctx, table.id, RecordCreate(values={cid(table, "Customer"): f"C{n}"})
            )
        ).record
        for n in range(3)
    ]
    started = await service.start_fill(ctx, table.id, quantity, FillStart(refill=True))
    assert started.fill is not None
    filler = ColumnFiller(db)
    payload = FillColumn(organization_id=ctx.organization_id, fill_id=started.fill.id)
    cell = await filler.next_cell(payload)
    assert isinstance(cell, _Cell) and cell.record_id == records[0].id
    await filler.settle(cell, _answer(7))
    await service.stop_fill(ctx, table.id, quantity)

    rest = await service.start_fill(
        ctx, table.id, quantity, FillStart(refill=True, rest=True, dry_run=True)
    )
    everything = await service.start_fill(
        ctx, table.id, quantity, FillStart(refill=True, dry_run=True)
    )

    assert rest.estimate.cells == 2 and everything.estimate.cells == 3

    # #3959 review: the next rest is still measured from the first refill's start,
    # so the record that refill reached is not taken again ahead of the last one.
    second = await service.start_fill(ctx, table.id, quantity, FillStart(refill=True, rest=True))
    assert second.fill is not None
    cell = await filler.next_cell(
        FillColumn(organization_id=ctx.organization_id, fill_id=second.fill.id)
    )
    assert isinstance(cell, _Cell) and cell.record_id == records[1].id
    await filler.settle(cell, _answer(8))
    await service.stop_fill(ctx, table.id, quantity)
    last = await service.start_fill(
        ctx, table.id, quantity, FillStart(refill=True, rest=True, dry_run=True)
    )
    assert last.estimate.cells == 1


async def test_empty_cells_no_fill_tried_come_before_ones_that_failed(db):
    """#3959 review: 500 cells that keep failing would otherwise take every next fill."""
    ctx, service, table = await _leads(db)
    quantity = uuid.UUID(cid(table, "Quantity"))
    failing = (
        await service.create_record(
            ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Old"})
        )
    ).record
    started = await service.start_fill(ctx, table.id, quantity, FillStart())
    assert started.fill is not None
    filler = ColumnFiller(db)
    payload = FillColumn(organization_id=ctx.organization_id, fill_id=started.fill.id)
    cell = await filler.next_cell(payload)
    assert isinstance(cell, _Cell)
    await filler.settle(cell, _Answered(failure="The model provider failed"))
    fresh = (
        await service.create_record(
            ctx, table.id, RecordCreate(values={cid(table, "Customer"): "New"})
        )
    ).record

    ids, total = await fill_repo.records_to_fill(
        db,
        organization_id=ctx.organization_id,
        table_id=table.id,
        key=str(quantity),
        refill=False,
        limit=1,
    )

    assert (ids, total) == ([fresh.id], 2)
    assert failing.id != fresh.id


async def test_cells_waiting_on_a_person_are_listed_and_accepted(db) -> None:
    """#3959 review: a review notification linked to a table with no way to find the cells."""
    from app.core.exceptions import ConflictError
    from app.repositories import virtual_table_repo

    ctx, service, table = await _leads(db)
    quantity = cid(table, "Quantity")
    column = uuid.UUID(quantity)

    async def record(state: str | None, value: object = None):
        made = (
            await service.create_record(
                ctx, table.id, RecordCreate(values={} if value is None else {quantity: value})
            )
        ).record
        if state is not None:
            row = await virtual_table_repo.get_record(
                db, made.id, table_id=table.id, organization_id=ctx.organization_id
            )
            assert row is not None
            row.cell_meta = {
                quantity: {
                    "state": state,
                    "agent_id": None,
                    "run_id": str(SEEN_RUN),
                    "fill_id": None,
                    "sources": [],
                    "note": "Two prices on the page",
                    "filled_at": datetime.now(UTC).isoformat(),
                }
            }
        return made

    failed = await record("failed")
    unsure = await record("needs_review", 7)
    await record("filled", 3)
    await record(None, 4)
    await db.flush()

    listed = await service.cells_to_review(ctx, table.id, column)
    assert [item.id for item in listed.items] == [unsure.id, failed.id]
    assert listed.items[0].cell_meta[quantity].note == "Two prices on the page"

    # #3959 review: a refill that answered again since the reviewer looked moved the
    # revision on, and the answer they never saw is not kept.
    with pytest.raises(ConflictError) as stale:
        await service.accept_cell(
            ctx, table.id, column, unsure.id, revision=unsure.revision + 1, run_id=SEEN_RUN
        )
    assert stale.value.details["current_revision"] == unsure.revision
    # A refill that wrote the same value kept the revision but replaced the run.
    with pytest.raises(ConflictError):
        await service.accept_cell(
            ctx, table.id, column, unsure.id, revision=unsure.revision, run_id=uuid.uuid4()
        )
    accepted = await service.accept_cell(
        ctx, table.id, column, unsure.id, revision=unsure.revision, run_id=SEEN_RUN
    )
    assert accepted.cell_meta[quantity].state == "filled"
    assert accepted.values[quantity] == 7 and accepted.revision == unsure.revision
    assert [item.id for item in (await service.cells_to_review(ctx, table.id, column)).items] == [
        failed.id
    ]
    with pytest.raises(ConflictError):
        await service.accept_cell(
            ctx, table.id, column, failed.id, revision=failed.revision, run_id=SEEN_RUN
        )
    with pytest.raises(NotFoundError):
        await service.accept_cell(ctx, table.id, column, uuid.uuid4(), revision=1, run_id=None)
    with pytest.raises(NotFoundError):
        await service.cells_to_review(ctx, table.id, uuid.UUID(cid(table, "Customer")))
