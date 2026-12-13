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
    RecordUpdate,
    SchemaUpdate,
    TableRead,
)
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.exceptions import (
    InvalidSchemaError,
    LossesChangedError,
    SchemaVersionConflictError,
)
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

    with pytest.raises(SchemaVersionConflictError):
        await service.preview_schema(
            ctx,
            table.id,
            change.model_copy(update={"expected_version": table.schema_version - 1}),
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

    # Consent names what the preview showed: a value written since is never emptied unseen.
    await service.update_record(
        ctx,
        table.id,
        written["3"].id,
        RecordUpdate(values={customer: "plenty"}, expected_revision=1),
    )
    with pytest.raises(LossesChangedError):
        await service.update_schema(
            ctx,
            table.id,
            change.model_copy(
                update={
                    "clear_unconvertible": [column.column_id],
                    "expected_losses": {column.column_id: column.losses},
                }
            ),
        )
    await service.update_record(
        ctx,
        table.id,
        written["3"].id,
        RecordUpdate(values={customer: "3"}, expected_revision=2),
    )
    again = (await service.preview_schema(ctx, table.id, change)).columns[0]
    assert again.losses == column.losses

    changed = await service.update_schema(
        ctx,
        table.id,
        change.model_copy(
            update={
                "clear_unconvertible": [column.column_id],
                "expected_losses": {column.column_id: again.losses},
            }
        ),
    )

    assert changed.schema_version == table.schema_version + 1
    three = await service.get_record(ctx, table.id, written["3"].id)
    assert three.values[customer] == 3 and three.revision == 4
    emptied = await service.get_record(ctx, table.id, written["lots"].id)
    assert customer not in emptied.values and emptied.revision == 2
    history = await service.list_revisions(ctx, table.id, emptied.id)
    assert history.items[0].before == {customer: "lots"} and history.items[0].after == {}
    blank = await service.get_record(ctx, table.id, written["  "].id)
    assert customer not in blank.values
    # The rewrite is a type change in the history, its old value read as the old column
    # read it, and no restore reaches back across it.
    assert history.items[0].operation == "retype"
    assert history.items[0].before_text == {customer: "lots"}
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


async def test_a_conversion_takes_the_cell_s_fill_meta_with_its_old_value(db) -> None:
    """#3959 review: an emptied cell kept the agent's answer and sources from before."""
    from app.repositories import virtual_table as virtual_table_repo

    ctx, service, table, customer, written = await _orders(db)
    record = await virtual_table_repo.get_record(
        db, written["lots"].id, table_id=table.id, organization_id=ctx.organization_id
    )
    assert record is not None
    record.cell_meta = {customer: {"state": "filled", "sources": [{"url": "https://a.example"}]}}
    await db.flush()
    change = SchemaUpdate(
        expected_version=table.schema_version, columns=_retyped(table, "Customer", "integer")
    )
    (column,) = (await service.preview_schema(ctx, table.id, change)).columns

    await service.update_schema(
        ctx,
        table.id,
        change.model_copy(
            update={
                "clear_unconvertible": [column.column_id],
                "expected_losses": {column.column_id: column.losses},
            }
        ),
    )

    await db.refresh(record)
    assert record.cell_meta is None


async def test_a_conversion_s_later_revision_restores_the_columns_it_converted_first(db) -> None:
    # Codex on #3959: one change converts two columns, each in a revision of its
    # own; the second already holds the first as converted, and restoring it after
    # the first column was edited was refused as if it held the old type.
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    customer, quantity = cid(table, "Customer"), cid(table, "Quantity")
    record = (
        await service.create_record(
            ctx, table.id, RecordCreate(values={customer: "3", quantity: 5})
        )
    ).record
    columns = [
        item.model_copy(update={"type": {"Customer": "integer", "Quantity": "text"}[item.label]})
        if item.label in {"Customer", "Quantity"}
        else item
        for item in _retyped(table, "Customer", "text")
    ]
    await service.update_schema(
        ctx, table.id, SchemaUpdate(expected_version=table.schema_version, columns=columns)
    )
    history = await service.list_revisions(ctx, table.id, record.id)
    second, first = (item for item in history.items if item.operation == "retype")
    (first_column,) = first.after
    converted = (await service.get_record(ctx, table.id, record.id)).values[first_column]
    edited = await service.update_record(
        ctx,
        table.id,
        record.id,
        RecordUpdate(
            values={first_column: 9 if first_column == customer else "nine"},
            expected_revision=second.revision,
        ),
    )

    restored = await service.restore_revision(
        ctx,
        table.id,
        record.id,
        second.revision,
        RecordRestore(expected_revision=edited.record.revision),
    )

    assert restored.record.values[first_column] == converted
