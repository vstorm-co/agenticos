"""Changing a column's type on the real database (#3900): preview, confirm, empty, keep.

The preview reads every value the change would touch and writes nothing; the change
itself empties only what the person confirmed, and each emptied value stays in its
record's history.
"""

import pytest

from app.core.exceptions import BadRequestError, NotFoundError
from app.schemas.virtual_table import (
    ColumnInput,
    RecordCreate,
    RecordRestore,
    SchemaUpdate,
    TableRead,
)
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.exceptions import InvalidSchemaError
from tests.integration.virtual_table_support import cid, ctx_for, make_org, make_user, orders_table

pytestmark = pytest.mark.anyio


def _retyped(table: TableRead, label: str, type_: str, **rest: object) -> list[ColumnInput]:
    return [
        ColumnInput.model_validate(
            {
                **item.model_dump(exclude={"revision"}),
                **({"type": type_, **rest} if item.label == label else {}),
            }
        )
        for item in table.columns
    ]


async def _orders(db):
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    customer = cid(table, "Customer")
    written = {
        text: (
            await service.create_record(ctx, table.id, RecordCreate(values={customer: text}))
        ).record
        for text in ("3", "4", "lots", "  ")
    }
    return ctx, service, table, customer, written


async def test_the_preview_counts_what_the_change_then_writes_and_writes_nothing(db) -> None:
    ctx, service, table, customer, written = await _orders(db)
    change = SchemaUpdate(
        expected_version=table.schema_version, columns=_retyped(table, "Customer", "integer")
    )

    preview = await service.preview_schema(ctx, table.id, change)

    (column,) = preview.columns
    assert (column.from_type, column.to_type, column.can_clear) == ("text", "integer", True)
    # Blank text is rewritten as an empty cell; only "lots" does not read as a number.
    assert (column.unchanged, column.rewritten, column.unconvertible) == (0, 3, 1)
    assert {(item.before, item.after) for item in column.examples} == {
        ("3", "3"),
        ("4", "4"),
        ("  ", ""),
        ("lots", None),
    }
    unchanged = await service.get_record(ctx, table.id, written["lots"].id)
    assert unchanged.revision == 1 and unchanged.values[customer] == "lots"
    assert (await service.describe_table(ctx, table.id)).schema_version == table.schema_version

    with pytest.raises(InvalidSchemaError, match="1 records hold a value"):
        await service.update_schema(ctx, table.id, change)

    changed = await service.update_schema(
        ctx,
        table.id,
        change.model_copy(update={"clear_unconvertible": [column.column_id]}),
    )

    assert changed.schema_version == table.schema_version + 1
    three = await service.get_record(ctx, table.id, written["3"].id)
    assert three.values[customer] == 3 and three.revision == 2
    emptied = await service.get_record(ctx, table.id, written["lots"].id)
    assert customer not in emptied.values and emptied.revision == 2
    history = await service.list_revisions(ctx, table.id, emptied.id)
    assert history.items[0].before == {customer: "lots"} and history.items[0].after == {}
    blank = await service.get_record(ctx, table.id, written["  "].id)
    assert customer not in blank.values
    # The rewrite is a type change in the history, and no restore reaches back across it.
    assert history.items[0].operation == "update"
    with pytest.raises(BadRequestError, match="changed type"):
        await service.restore_revision(
            ctx, table.id, three.id, 1, RecordRestore(expected_revision=three.revision)
        )


async def test_a_date_and_time_becomes_its_day_in_the_given_time_zone(db) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    placed = cid(table, "Placed")
    late = await service.create_record(
        ctx, table.id, RecordCreate(values={placed: "2026-12-09T23:30:00+00:00"})
    )
    change = SchemaUpdate(
        expected_version=table.schema_version,
        columns=_retyped(table, "Placed", "date"),
        time_zone="Europe/Warsaw",
    )

    (preview,) = (await service.preview_schema(ctx, table.id, change)).columns
    assert preview.rewritten == 1 and preview.examples[0].after == "2026-12-10"
    await service.update_schema(ctx, table.id, change)

    assert (await service.get_record(ctx, table.id, late.record.id)).values[placed] == "2026-12-10"


async def test_a_required_column_is_never_emptied_even_when_confirmed(db) -> None:
    ctx, service, table, _, _ = await _orders(db)
    change = SchemaUpdate(
        expected_version=table.schema_version,
        columns=_retyped(table, "Customer", "integer", nullable=False, default=0),
    )
    (preview,) = (await service.preview_schema(ctx, table.id, change)).columns
    assert preview.can_clear is False and preview.unconvertible == 2

    with pytest.raises(InvalidSchemaError, match="required column cannot be emptied"):
        await service.update_schema(
            ctx,
            table.id,
            change.model_copy(update={"clear_unconvertible": [preview.column_id]}),
        )


async def test_another_organization_cannot_preview_a_table(db) -> None:
    ctx, service, table, _, _ = await _orders(db)
    stranger = await make_user(db)
    elsewhere = ctx_for(stranger, await make_org(db, owner=stranger))

    with pytest.raises(NotFoundError):
        await service.preview_schema(
            elsewhere,
            table.id,
            SchemaUpdate(
                expected_version=table.schema_version,
                columns=_retyped(table, "Customer", "integer"),
            ),
        )
