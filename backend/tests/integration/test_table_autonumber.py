"""Automatic number columns on the real database (#3900): given on insert, never reused."""

import pytest

from app.schemas.virtual_table import (
    ColumnInput,
    RecordCreate,
    RecordExportQuery,
    RecordUpdate,
    SchemaUpdate,
)
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.exceptions import InvalidRecordError
from tests.integration.virtual_table_support import (
    cid,
    column,
    ctx_for,
    make_org,
    make_user,
    orders_table,
)

pytestmark = pytest.mark.anyio


def _inputs(table) -> list[ColumnInput]:
    return [
        ColumnInput.model_validate(item.model_dump(exclude={"revision"})) for item in table.columns
    ]


async def test_existing_records_are_numbered_oldest_first_and_new_ones_continue(db) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    customer = cid(table, "Customer")
    first = await service.create_record(ctx, table.id, RecordCreate(values={customer: "Acme"}))
    second = await service.create_record(ctx, table.id, RecordCreate(values={customer: "Beta"}))

    table = await service.update_schema(
        ctx,
        table.id,
        SchemaUpdate(
            expected_version=table.schema_version,
            columns=[*_inputs(table), column("Key", "autonumber", prefix="ORD")],
        ),
    )
    key = cid(table, "Key")
    numbered = await service.get_record(ctx, table.id, first.record.id)
    assert numbered.values[key] == 1
    assert numbered.revision == 2
    assert (await service.get_record(ctx, table.id, second.record.id)).values[key] == 2
    history = await service.list_revisions(ctx, table.id, first.record.id)
    assert history.items[0].after == {key: 1}

    third = await service.create_record(ctx, table.id, RecordCreate(values={customer: "Cobalt"}))
    assert third.record.values[key] == 3
    await service.delete_record(ctx, table.id, third.record.id, expected_revision=1)
    fourth = await service.create_record(ctx, table.id, RecordCreate(values={customer: "Delta"}))
    assert fourth.record.values[key] == 4
    export = await service.export_records(ctx, table.id, RecordExportQuery(columns=[customer, key]))
    lines = "".join([line async for line in export.lines]).splitlines()
    assert lines[1:] == ["Acme,ORD-1", "Beta,ORD-2", "Delta,ORD-4"]


async def test_a_number_cannot_be_written_or_restored_over(db) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    table = await service.update_schema(
        ctx,
        table.id,
        SchemaUpdate(
            expected_version=table.schema_version,
            columns=[*_inputs(table), column("Key", "autonumber")],
        ),
    )
    key = cid(table, "Key")

    with pytest.raises(InvalidRecordError, match="automatically"):
        await service.create_record(ctx, table.id, RecordCreate(values={key: 9}))
    created = await service.create_record(ctx, table.id, RecordCreate(values={}))
    with pytest.raises(InvalidRecordError, match="automatically"):
        await service.update_record(
            ctx,
            table.id,
            created.record.id,
            RecordUpdate(expected_revision=created.record.revision, values={key: 9}),
        )
    assert created.record.values[key] == 1


async def test_each_table_counts_on_its_own(db) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    tables = []
    for name in ("Left", "Right"):
        table = await orders_table(service, ctx, name=name)
        tables.append(
            await service.update_schema(
                ctx,
                table.id,
                SchemaUpdate(
                    expected_version=table.schema_version,
                    columns=[*_inputs(table), column("Key", "autonumber")],
                ),
            )
        )
    left, right = tables
    await service.create_record(ctx, left.id, RecordCreate(values={}))
    await service.create_record(ctx, left.id, RecordCreate(values={}))
    made = await service.create_record(ctx, right.id, RecordCreate(values={}))

    assert made.record.values[cid(right, "Key")] == 1


async def test_numbering_that_grows_a_record_past_the_limit_writes_nothing(db, monkeypatch) -> None:
    """#3959 review: a schema change rewrote records without the per-record size limit."""
    from contextlib import asynccontextmanager

    from app.core.config import settings
    from app.services.virtual_tables import quotas
    from app.services.virtual_tables.exceptions import QuotaExceededError

    @asynccontextmanager
    async def same_session():
        yield db

    # The refusal's audit opens its own connection, which would wait on this test's
    # uncommitted organization.
    monkeypatch.setattr(quotas, "get_worker_db_context", same_session)

    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    customer = cid(table, "Customer")
    full = await service.create_record(ctx, table.id, RecordCreate(values={customer: "x" * 40}))
    measured = len(f'{{"{customer}":"{"x" * 40}"}}'.encode())
    monkeypatch.setattr(settings, "TABLES_MAX_RECORD_BYTES", measured + 5)

    with pytest.raises(QuotaExceededError, match=f"such as record {full.record.id}"):
        await service.update_schema(
            ctx,
            table.id,
            SchemaUpdate(
                expected_version=table.schema_version,
                columns=[*_inputs(table), column("Key", "autonumber")],
            ),
        )

    kept = await service.get_record(ctx, table.id, full.record.id)
    assert kept.revision == 1 and len(kept.values) == 1
