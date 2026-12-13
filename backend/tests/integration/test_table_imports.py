"""A CSV file imported into a table in the background, on the real database.

The parts are stored in a directory of the test's own and the worker's sessions are
the test's, so everything else is real: the import row and its one-at-a-time index,
the parts in order, the rows read across parts and windows, refusals kept with their
line, the table filling up, a Stop, a member who loses the table, and the sweep.
"""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.db.models.background_job import BackgroundJob
from app.db.models.organization import OrganizationMember
from app.db.models.table_import import TableImport
from app.repositories import table_import_repo
from app.schemas.virtual_table import (
    ColumnInput,
    ImportCreate,
    RecordQuery,
    SchemaUpdate,
    TableRead,
)
from app.services.file_storage import LocalFileStorage
from app.services.virtual_tables import VirtualTableService, imports, quotas
from app.services.virtual_tables.exceptions import QuotaExceededError
from app.services.virtual_tables.imports import TableImporter, import_file, sweep_imports
from app.worker.jobs import ImportTableFile
from tests.integration.virtual_table_support import cid, ctx_for, make_org, make_user, orders_table

pytestmark = pytest.mark.anyio


def _sent(data: bytes):
    """A part's body as the route hands it over: read on demand, refused past its limit."""
    reads: list[int] = []

    async def read(limit: int) -> bytes:
        reads.append(limit)
        return data

    read.reads = reads  # type: ignore[attr-defined]
    return read


FILE = (
    "﻿Customer,Quantity,Status,Ref,Paid\n"
    "Acme,3,open,A-1,yes\n"
    '"Bolt, Inc.",four,Shipped,A-2,no\n'
    "\n"
    "Cog,5,Closed,A-3,1\n"
    '"Dyn\namo",7,OPEN,A-4,0\n'
    "Echo,8,Shipped,A-5,true"
).encode()


@pytest.fixture
def storage(tmp_path, monkeypatch) -> LocalFileStorage:
    local = LocalFileStorage(tmp_path)
    monkeypatch.setattr(imports, "get_file_storage", lambda: local)
    return local


@pytest.fixture
def small(monkeypatch) -> None:
    """Parts and windows a few rows long, so a row crosses both."""
    monkeypatch.setattr(imports, "PART_BYTES", 32)
    monkeypatch.setattr(imports, "WINDOW_BYTES", 40)


@asynccontextmanager
async def _same(db) -> AsyncGenerator[object]:
    yield db


@pytest.fixture
def worker_db(db, monkeypatch):
    monkeypatch.setattr(imports, "get_worker_db_context", lambda: _same(db))
    return db


async def _orders(db):
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    return ctx, service, await orders_table(service, ctx)


def _mapping(table: TableRead) -> list[str | None]:
    return [
        cid(table, "Customer"),
        cid(table, "Quantity"),
        cid(table, "Status"),
        "external_id",
        None,
    ]


async def _upload(service, ctx, table, data: bytes = FILE, **create: object):
    started = await service.start_import(
        ctx,
        table.id,
        ImportCreate.model_validate(
            {
                "file_name": "orders.csv",
                "size_bytes": len(data),
                "mapping": _mapping(table),
                **create,
            }
        ),
    )
    size = started.part_bytes
    read = started
    for index in range(0, len(data), size):
        read = await service.upload_import_part(
            ctx, table.id, started.id, index // size, _sent(data[index : index + size])
        )
    return read


async def _run(db, ctx, read) -> int:
    """Step the import until it ends; how many steps left more to read."""
    payload = ImportTableFile(organization_id=ctx.organization_id, import_id=read.id)
    steps = 0
    while await TableImporter(db).step(payload):
        steps += 1
    return steps


async def _records(service, ctx, table) -> dict[str, dict[str, object]]:
    listed = await service.list_records(ctx, table.id, RecordQuery(limit=50))
    return {record.external_id: record.values for record in listed.items}


async def test_a_file_is_uploaded_in_parts_and_read_row_by_row_across_them(db, storage, small):
    ctx, service, table = await _orders(db)

    read = await _upload(service, ctx, table)

    assert read.state == "running" and read.received_bytes == len(FILE)
    jobs = (
        await db.execute(
            select(func.count())
            .select_from(BackgroundJob)
            .where(BackgroundJob.kind == "import-table-file")
        )
    ).scalar_one()
    assert jobs == 1
    assert await _run(db, ctx, read) > 1
    done = await service.get_import(ctx, table.id, read.id)
    assert (done.state, done.offset, done.rows) == ("done", len(FILE), 6)
    assert (done.created, done.refused) == (3, 2)
    assert [(failure.line, failure.message) for failure in done.failures] == [
        (3, "Quantity: Expected a number"),
        (5, "Status: That is not one of the column's options"),
    ]
    status = next(column for column in table.columns if column.label == "Status")
    open_id, shipped_id = (str(option.id) for option in status.options)
    records = await _records(service, ctx, table)
    assert records["A-1"] == {
        cid(table, "Customer"): "Acme",
        cid(table, "Quantity"): 3,
        cid(table, "Status"): open_id,
    }
    assert records["A-4"][cid(table, "Customer")] == "Dyn\namo"
    assert records["A-5"][cid(table, "Status")] == shipped_id


async def test_a_timestamp_without_an_offset_is_read_in_the_zone_the_import_names(db, storage):
    ctx, service, table = await _orders(db)
    data = b"Ref,Placed\nA-1,2026-12-12T09:30\nA-2,2026-12-12\n"
    read = await _upload(
        service,
        ctx,
        table,
        data,
        mapping=["external_id", cid(table, "Placed")],
        time_zone="Europe/Warsaw",
    )

    await _run(db, ctx, read)

    records = await _records(service, ctx, table)
    placed = cid(table, "Placed")
    assert records["A-1"][placed] == "2026-12-12T08:30:00.000000+00:00"
    assert records["A-2"][placed] == "2026-12-12T00:00:00.000000+00:00"


async def test_parts_go_in_order_at_their_length_from_the_member_who_started(db, storage, small):
    ctx, service, table = await _orders(db)
    started = await service.start_import(
        ctx,
        table.id,
        ImportCreate(file_name="o.csv", size_bytes=40, mapping=_mapping(table)),
    )

    with pytest.raises(ConflictError) as early:
        await service.upload_import_part(ctx, table.id, started.id, 1, _sent(b"x" * 8))
    assert early.value.details == {"expected_index": 0}
    with pytest.raises(BadRequestError) as short:
        await service.upload_import_part(ctx, table.id, started.id, 0, _sent(b"x" * 31))
    assert short.value.details == {"expected_bytes": 32}
    part = _sent(b"x" * 32)
    first = await service.upload_import_part(ctx, table.id, started.id, 0, part)
    # Read for exactly the part's length, never the deployment's largest part.
    assert part.reads == [32]
    again = await service.upload_import_part(ctx, table.id, started.id, 0, _sent(b"y" * 32))
    assert first.received_bytes == again.received_bytes == 32
    other = await make_user(db)
    db.add(OrganizationMember(organization_id=ctx.organization_id, user_id=other.id, role="admin"))
    await db.flush()
    stranger = _sent(b"x" * 8)
    with pytest.raises(NotFoundError):
        await service.upload_import_part(
            replace(ctx, user_id=other.id), table.id, started.id, 1, stranger
        )
    # #3959 review: refused before a byte of the body is read.
    assert stranger.reads == []
    # The same member under a key holds only that key's scopes, which the
    # import queued as the session would not keep.
    with pytest.raises(NotFoundError):
        await service.upload_import_part(
            replace(ctx, api_key_id=uuid.uuid4()), table.id, started.id, 1, _sent(b"x" * 8)
        )
    with pytest.raises(ConflictError, match="already importing"):
        await service.start_import(
            ctx, table.id, ImportCreate(file_name="o.csv", size_bytes=4, mapping=_mapping(table))
        )


@pytest.mark.parametrize(
    ("mapping", "message"),
    [
        ([None, None], "at least one column"),
        (["external_id", "external_id"], "same column"),
        ([str(uuid.uuid4())], "not one this table can write"),
    ],
)
async def test_a_mapping_that_writes_nothing_or_nowhere_is_refused(db, mapping, message):
    ctx, service, table = await _orders(db)

    with pytest.raises(BadRequestError, match=message):
        await service.start_import(
            ctx, table.id, ImportCreate(file_name="o.csv", size_bytes=4, mapping=mapping)
        )


async def test_a_file_larger_than_an_import_takes_is_refused(db, monkeypatch):
    ctx, service, table = await _orders(db)
    monkeypatch.setattr(settings, "TABLES_MAX_IMPORT_BYTES", 10)

    with pytest.raises(BadRequestError) as refused:
        await service.start_import(
            ctx, table.id, ImportCreate(file_name="o.csv", size_bytes=11, mapping=_mapping(table))
        )
    assert refused.value.details == {"max_bytes": 10}


async def test_an_organizations_imports_share_one_staging_limit_across_tables(
    db, storage, monkeypatch
):
    # Codex on #3959: one unfinished import on each of many tables held a file each.
    ctx, service, table = await _orders(db)
    other = await orders_table(service, ctx, name="Returns")
    monkeypatch.setattr(settings, "TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION", 10)
    monkeypatch.setattr(quotas, "get_worker_db_context", lambda: _same(db))
    first = await service.start_import(
        ctx, table.id, ImportCreate(file_name="o.csv", size_bytes=6, mapping=_mapping(table))
    )

    refused_create = ImportCreate(file_name="r.csv", size_bytes=5, mapping=_mapping(other))
    with pytest.raises(QuotaExceededError) as refused:
        await service.start_import(ctx, other.id, refused_create)
    assert refused.value.details == {"quota": "import_bytes", "limit": 10}

    # Stopped before any part arrived, the first import holds nothing.
    await service.stop_import(ctx, table.id, first.id)
    started = await service.start_import(ctx, other.id, refused_create)
    assert started.state == "uploading"


async def test_an_import_runs_as_a_member_never_as_an_agent(db):
    ctx, service, table = await _orders(db)

    with pytest.raises(BadRequestError, match="runs as a member"):
        await service.start_import(
            replace(ctx, principal_agent_id=uuid.uuid4()),
            table.id,
            ImportCreate(file_name="o.csv", size_bytes=4, mapping=_mapping(table)),
        )


async def test_the_file_stops_where_the_table_is_full(db, storage, monkeypatch):
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)
    monkeypatch.setattr(settings, "TABLES_MAX_RECORDS_PER_TABLE", 2)
    # The refusal audits in a session of its own, which would wait for the audit
    # chain this test's open transaction already holds.
    monkeypatch.setattr(quotas, "get_worker_db_context", lambda: _same(db))

    await _run(db, ctx, read)

    done = await service.get_import(ctx, table.id, read.id)
    assert (done.state, done.stop_reason, done.created) == ("stopped", "limit", 2)
    listed = await service.list_imports(ctx, table.id)
    assert (listed.records, listed.record_limit) == (2, 2)
    with pytest.raises(QuotaExceededError):
        await service.start_import(
            ctx, table.id, ImportCreate(file_name="o.csv", size_bytes=4, mapping=_mapping(table))
        )
    # Codex on #3959: updates need no room, and a row that would add a record
    # still meets the quota when it is written.
    update = await service.start_import(
        ctx,
        table.id,
        ImportCreate(
            file_name="o.csv", size_bytes=4, mapping=_mapping(table), update_existing=True
        ),
    )
    assert update.state == "uploading"


async def test_a_file_that_is_not_utf8_stops_at_the_line_that_is_not(db, storage):
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table, b"Customer,Quantity\nAcme,1\nB\xf3br,2\nCog,3\n")

    await _run(db, ctx, read)

    done = await service.get_import(ctx, table.id, read.id)
    assert (done.state, done.stop_reason, done.created) == ("stopped", "unreadable", 1)
    assert [(failure.line, failure.message) for failure in done.failures] == [
        (3, "The row is not UTF-8 text")
    ]


async def test_a_row_longer_than_any_window_stops_the_import(db, storage, monkeypatch):
    monkeypatch.setattr(imports, "WINDOW_BYTES", 8)
    monkeypatch.setattr(imports, "MAX_WINDOW_BYTES", 16)
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table, b'Customer\n"' + b"x" * 40 + b'"\nAcme\n')

    await _run(db, ctx, read)

    done = await service.get_import(ctx, table.id, read.id)
    assert (done.stop_reason, done.failures[0].message) == (
        "unreadable",
        "The row is longer than a row may be",
    )


async def test_a_stopped_import_reads_no_further_and_its_parts_are_removed(db, storage, worker_db):
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)
    stopped = await service.stop_import(ctx, table.id, read.id)
    assert (stopped.state, stopped.stop_reason) == ("stopped", "asked")
    assert (await service.stop_import(ctx, table.id, read.id)).finished_at == stopped.finished_at

    await import_file(ImportTableFile(organization_id=ctx.organization_id, import_id=read.id))

    assert (await service.get_import(ctx, table.id, read.id)).created == 0
    row = await table_import_repo.get(db, read.id, organization_id=ctx.organization_id)
    assert row is not None and row.stored is False
    assert not list(storage.base_dir.rglob("*/table-imports/*/*"))


async def test_a_new_import_first_removes_the_parts_a_stopped_one_left(db, storage, small):
    # Start, send a part, stop, again: without this the parts piled up until the sweep.
    ctx, service, table = await _orders(db)
    create = ImportCreate(file_name="o.csv", size_bytes=len(FILE), mapping=_mapping(table))
    first = await service.start_import(ctx, table.id, create)
    await service.upload_import_part(ctx, table.id, first.id, 0, _sent(FILE[: first.part_bytes]))
    await service.stop_import(ctx, table.id, first.id)
    assert list(storage.base_dir.rglob(f"*/table-imports/{first.id}/*"))

    second = await service.start_import(ctx, table.id, create)

    assert second.state == "uploading"
    assert not list(storage.base_dir.rglob(f"*/table-imports/{first.id}/*"))
    row = await table_import_repo.get(db, first.id, organization_id=ctx.organization_id)
    assert row is not None and row.stored is False


async def test_a_table_keeps_only_its_newest_ended_imports(db, storage, small, monkeypatch):
    # Codex on #3959: starting and stopping in a loop left a row for every file.
    monkeypatch.setattr(imports, "KEPT_ENDED", 2)
    ctx, service, table = await _orders(db)
    create = ImportCreate(file_name="o.csv", size_bytes=len(FILE), mapping=_mapping(table))
    for _ in range(4):
        started = await service.start_import(ctx, table.id, create)
        await service.stop_import(ctx, table.id, started.id)

    latest = await service.start_import(ctx, table.id, create)

    kept = await db.scalars(select(TableImport.state).where(TableImport.table_id == table.id))
    assert sorted(kept.all()) == ["stopped", "stopped", "uploading"]
    assert latest.state == "uploading"


async def test_parts_that_cannot_be_removed_hold_the_next_import(db, storage, small, monkeypatch):
    ctx, service, table = await _orders(db)
    create = ImportCreate(file_name="o.csv", size_bytes=len(FILE), mapping=_mapping(table))
    first = await service.start_import(ctx, table.id, create)
    await service.upload_import_part(ctx, table.id, first.id, 0, _sent(FILE[: first.part_bytes]))
    await service.stop_import(ctx, table.id, first.id)

    async def refuse(prefix: str) -> None:
        raise OSError("disk busy")

    monkeypatch.setattr(storage, "delete_prefix", refuse)
    with pytest.raises(ConflictError) as refused:
        await service.start_import(ctx, table.id, create)
    assert refused.value.details == {"import_id": str(first.id)}
    assert [item.id for item in (await service.list_imports(ctx, table.id)).imports] == [first.id]


async def test_a_member_who_lost_the_table_stops_the_import(db, storage):
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)
    await db.execute(delete(OrganizationMember).where(OrganizationMember.user_id == ctx.user_id))

    await _run(db, ctx, read)

    row = await table_import_repo.get(db, read.id, organization_id=ctx.organization_id)
    assert row is not None and (row.state, row.stop_reason) == ("stopped", "access")


async def test_an_archived_table_stops_the_import(db, storage):
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)
    await service.archive_table(ctx, table.id)

    await _run(db, ctx, read)

    row = await table_import_repo.get(db, read.id, organization_id=ctx.organization_id)
    assert row is not None and row.stop_reason == "access"


@pytest.mark.parametrize("change", ["archive", "retype"])
async def test_a_mapped_column_changed_between_windows_stops_the_import(db, storage, small, change):
    """#3959 review: each window read the columns afresh and skipped one archived since,
    so "Ada, 1200" was taken as Ada alone and counted as written."""
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)
    payload = ImportTableFile(organization_id=ctx.organization_id, import_id=read.id)
    assert await TableImporter(db).step(payload)
    first = await table_import_repo.get(db, read.id, organization_id=ctx.organization_id)
    assert first is not None
    offset, created = first.offset, first.created

    current = await service.describe_table(ctx, table.id)
    columns = [
        column.model_copy(
            update={"archived": True}
            if change == "archive"
            else {"type": "text", "options": [], "default": None}
        )
        if column.label == "Quantity"
        else column
        for column in current.columns
    ]
    await service.update_schema(
        ctx,
        table.id,
        SchemaUpdate(
            expected_version=current.schema_version,
            columns=[ColumnInput.model_validate(column.model_dump()) for column in columns],
            clear_unconvertible=[uuid.UUID(cid(table, "Quantity"))] if change == "retype" else [],
        ),
    )

    assert not await TableImporter(db).step(payload)

    row = await table_import_repo.get(db, read.id, organization_id=ctx.organization_id)
    assert row is not None and (row.state, row.stop_reason) == ("stopped", "changed")
    # Stopped where the last written row ended: nothing of the next window is written.
    assert (row.offset, row.created) == (offset, created)


async def test_a_window_of_many_narrow_rows_is_written_a_bounded_number_at_a_time(
    db, storage, monkeypatch
):
    """#3959 review: one window of narrow rows could hold tens of thousands of rows,
    all written in one transaction holding the table's write lock."""
    monkeypatch.setattr(imports, "ROWS_PER_STEP", 2)
    ctx, service, table = await _orders(db)
    data = (
        "Customer,Quantity,Status,Ref,Paid\n"
        + "".join(f"C{n},1,open,R-{n},yes\n" for n in range(5))
    ).encode()
    read = await _upload(service, ctx, table, data)

    assert await _run(db, ctx, read) == 2

    done = await service.get_import(ctx, table.id, read.id)
    assert (done.state, done.offset, done.created) == ("done", len(data), 5)


async def test_a_job_imports_its_windows_then_queues_the_rest(
    db, storage, small, worker_db, monkeypatch
):
    monkeypatch.setattr(imports, "TRANSACTIONS_PER_JOB", 1)
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)
    await db.execute(
        update(BackgroundJob)
        .where(BackgroundJob.kind == "import-table-file")
        .values(status="succeeded")
    )

    await import_file(ImportTableFile(organization_id=ctx.organization_id, import_id=read.id))

    moved = await service.get_import(ctx, table.id, read.id)
    assert moved.state == "running" and 0 < moved.offset < len(FILE)
    queued = (
        await db.execute(
            select(func.count())
            .select_from(BackgroundJob)
            .where(BackgroundJob.kind == "import-table-file", BackgroundJob.status == "queued")
        )
    ).scalar_one()
    assert queued == 1


async def test_the_sweep_ends_what_was_left_and_removes_ended_parts(db, storage, worker_db):
    ctx, service, table = await _orders(db)
    left = await service.start_import(
        ctx, table.id, ImportCreate(file_name="o.csv", size_bytes=64, mapping=_mapping(table))
    )
    second = await orders_table(service, ctx, name="Orders 2")
    stalled = await _upload(service, ctx, second)
    await db.execute(
        update(TableImport)
        .where(TableImport.id.in_([left.id, stalled.id]))
        .values(updated_at=func.now() - timedelta(days=2))
    )

    await sweep_imports()

    assert (await service.get_import(ctx, table.id, left.id)).stop_reason == "expired"
    swept = await table_import_repo.get(db, stalled.id, organization_id=ctx.organization_id)
    assert swept is not None and (swept.stop_reason, swept.stored) == ("failed", False)


async def test_one_unfinished_import_a_table_is_held_by_the_database(db, storage):
    ctx, service, table = await _orders(db)
    started = await service.start_import(
        ctx, table.id, ImportCreate(file_name="o.csv", size_bytes=4, mapping=_mapping(table))
    )
    row = await table_import_repo.get(db, started.id, organization_id=ctx.organization_id)
    assert row is not None

    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(
                TableImport(
                    organization_id=row.organization_id,
                    table_id=row.table_id,
                    file_name="again.csv",
                    size_bytes=4,
                    received_bytes=0,
                    part_bytes=4,
                    delimiter=",",
                    mapping=[None],
                    update_existing=False,
                    state="running",
                    offset=0,
                    rows_read=0,
                    created=0,
                    updated=0,
                    refused=0,
                    failures=[],
                    stored=True,
                )
            )
            await db.flush()


async def test_an_import_is_found_only_under_its_own_table(db, storage):
    ctx, service, table = await _orders(db)
    other = await orders_table(service, ctx, name="Orders 2")
    read = await _upload(service, ctx, table)

    with pytest.raises(NotFoundError, match="Import not found"):
        await service.get_import(ctx, other.id, read.id)
    with pytest.raises(NotFoundError, match="Import not found"):
        await service.get_import(ctx, table.id, uuid.uuid4())


async def test_a_later_part_of_an_import_that_stopped_is_refused(db, storage, small):
    ctx, service, table = await _orders(db)
    started = await service.start_import(
        ctx,
        table.id,
        ImportCreate(file_name="o.csv", size_bytes=len(FILE), mapping=_mapping(table)),
    )
    await service.stop_import(ctx, table.id, started.id)

    with pytest.raises(ConflictError, match="no longer taking parts"):
        await service.upload_import_part(ctx, table.id, started.id, 1, _sent(b"x" * 32))


async def test_rows_the_table_refuses_are_kept_up_to_the_limit_and_counted_past_it(
    db, storage, monkeypatch
):
    monkeypatch.setattr(imports, "KEPT_FAILURES", 2)
    ctx, service, table = await _orders(db)
    too_long = "R" * 256
    data = (
        "Customer,Quantity,Status,Ref,Paid\n"
        f"Acme,1,open,{too_long},yes\n"
        "Bolt,1,open,B-1,yes\n"
        "Bolt again,1,open,B-1,yes\n"
        "Cog,x,open,C-1,yes\n"
    ).encode()
    read = await _upload(service, ctx, table, data)

    await _run(db, ctx, read)

    done = await service.get_import(ctx, table.id, read.id)
    assert (done.state, done.created, done.refused) == ("done", 1, 3)
    assert [failure.line for failure in done.failures] == [2, 5]
    assert done.failures[0].message.startswith("external_id:")


async def test_a_table_lost_while_its_rows_are_written_stops_the_import(db, storage, monkeypatch):
    from app.services.virtual_tables.exceptions import TableArchivedError

    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)

    async def archived(*_args, **_kwargs):
        raise TableArchivedError(table_id=table.id)

    monkeypatch.setattr(TableImporter, "create_records", archived)
    await _run(db, ctx, read)

    row = await table_import_repo.get(db, read.id, organization_id=ctx.organization_id)
    assert row is not None and (row.stop_reason, row.created) == ("access", 0)


async def test_a_table_the_member_can_no_longer_find_stops_the_import(db, storage, monkeypatch):
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)

    async def gone(*_args, **_kwargs):
        raise NotFoundError(message="Table not found")

    monkeypatch.setattr(TableImporter, "_load_table", gone)
    await _run(db, ctx, read)

    row = await table_import_repo.get(db, read.id, organization_id=ctx.organization_id)
    assert row is not None and row.stop_reason == "access"


async def test_an_import_that_ended_is_not_queued_again(db, storage):
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)
    await service.stop_import(ctx, table.id, read.id)
    before = await db.scalar(select(func.count()).select_from(BackgroundJob))

    await TableImporter(db).continue_later(
        ImportTableFile(organization_id=ctx.organization_id, import_id=read.id)
    )

    assert await db.scalar(select(func.count()).select_from(BackgroundJob)) == before


async def test_parts_that_cannot_be_removed_stay_marked_stored_for_the_sweep(
    db, storage, worker_db, monkeypatch
):
    ctx, service, table = await _orders(db)
    read = await _upload(service, ctx, table)
    await service.stop_import(ctx, table.id, read.id)

    async def refuse(prefix: str) -> None:
        raise OSError("disk busy")

    with monkeypatch.context() as patched:
        patched.setattr(storage, "delete_prefix", refuse)
        await imports._discard(ctx.organization_id, read.id)
    row = await table_import_repo.get(db, read.id, organization_id=ctx.organization_id)
    assert row is not None and row.stored is True

    # An import removed meanwhile leaves nothing to mark.
    await imports._discard(ctx.organization_id, uuid.uuid4())
