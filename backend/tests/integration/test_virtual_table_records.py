"""Record operations against a real database: typing, revisions, history, events, listing."""

import uuid

import pytest
from sqlalchemy import event, func, select

from app.core.exceptions import AlreadyExistsError, NotFoundError
from app.db.models.resource_grant import GrantLevel
from app.db.models.virtual_table import (
    VirtualTableOutbox,
    VirtualTableRecord,
    VirtualTableRecordHistory,
)
from app.repositories import resource_grant_repo, virtual_table_repo
from app.repositories.virtual_table import SortClause
from app.schemas.table_view import TableViewConfig
from app.schemas.virtual_table import (
    OptionInput,
    RecordCountQuery,
    RecordCreate,
    RecordFilter,
    RecordQuery,
    RecordRead,
    RecordSort,
    RecordUpdate,
    RecordUpsert,
    SchemaUpdate,
    TableCreate,
)
from app.services.access import TABLE
from app.services.virtual_tables import ReadDeadline, VirtualTableService
from app.services.virtual_tables import records as records_module
from app.services.virtual_tables.exceptions import (
    InvalidQueryError,
    InvalidRecordError,
    InvalidSchemaError,
    RevisionConflictError,
    RevisionRequiredError,
)
from tests.integration.virtual_table_support import (
    bound_view,
    cid,
    column,
    ctx_for,
    insert_rows,
    make_org,
    make_user,
    orders_table,
    shaped_size,
    shaper,
)

pytestmark = pytest.mark.anyio


async def _setup(db):
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    service = VirtualTableService(db)
    ctx = ctx_for(owner, org)
    return service, ctx, await orders_table(service, ctx), org


async def _count(db, model, **where) -> int:
    query = select(func.count()).select_from(model)
    for field, value in where.items():
        query = query.where(getattr(model, field) == value)
    return await db.scalar(query)


async def test_a_created_record_has_revision_one_history_and_one_created_event(db):
    service, ctx, table, org = await _setup(db)
    customer = cid(table, "Customer")

    written = await service.create_record(
        ctx, table.id, RecordCreate(external_id="A-1", values={customer: "  Acme  "})
    )

    assert written.created and not written.replayed
    assert written.record.revision == 1 and written.record.schema_version == 1
    assert written.record.values == {customer: "  Acme  "}
    history = (await db.scalars(select(VirtualTableRecordHistory))).all()
    assert [(h.operation, h.revision, h.before) for h in history] == [("create", 1, None)]
    events = (await db.scalars(select(VirtualTableOutbox))).all()
    assert len(events) == 1
    assert events[0].event_type == "table.record.created"
    assert events[0].payload["record_id"] == str(written.record.id)
    assert events[0].dispatched_at is None
    assert events[0].organization_id == org.id


async def test_get_exists_and_lookup_by_external_id(db):
    service, ctx, table, _org = await _setup(db)
    written = await service.create_record(ctx, table.id, RecordCreate(external_id="A-1", values={}))

    assert (await service.get_record(ctx, table.id, written.record.id)).external_id == "A-1"
    assert (await service.get_record_by_external_id(ctx, table.id, "A-1")).id == written.record.id
    assert await service.record_exists(ctx, table.id, "A-1") is True
    assert await service.record_exists(ctx, table.id, "nope") is False
    with pytest.raises(NotFoundError):
        await service.get_record(ctx, table.id, uuid.uuid4())
    with pytest.raises(NotFoundError):
        await service.get_record_by_external_id(ctx, table.id, "nope")


async def test_a_taken_external_id_is_a_conflict_and_an_untaken_one_may_repeat_as_null(db):
    service, ctx, table, _org = await _setup(db)
    await service.create_record(ctx, table.id, RecordCreate(external_id="A-1", values={}))

    with pytest.raises(AlreadyExistsError):
        await service.create_record(ctx, table.id, RecordCreate(external_id="A-1", values={}))
    await service.create_record(ctx, table.id, RecordCreate(values={}))
    await service.create_record(ctx, table.id, RecordCreate(values={}))
    assert await _count(db, VirtualTableRecord) == 3


@pytest.mark.security
async def test_invalid_values_are_refused_per_field_and_nothing_is_written(db):
    service, ctx, table, _org = await _setup(db)
    quantity, paid = cid(table, "Quantity"), cid(table, "Paid")
    stray = str(uuid.uuid4())

    with pytest.raises(InvalidRecordError) as raised:
        await service.create_record(
            ctx,
            table.id,
            RecordCreate(values={quantity: "many", paid: "yes", stray: 1}),
        )

    fields = {item["field"] for item in raised.value.details["fields"]}
    assert fields == {f"values.{quantity}", f"values.{paid}", f"values.{stray}"}
    assert await _count(db, VirtualTableRecord) == 0
    assert await _count(db, VirtualTableOutbox) == 0


async def test_every_column_type_round_trips_its_value(db):
    service, ctx, table, _org = await _setup(db)
    status = next(c for c in table.columns if c.label == "Status").options[0].id
    tags = [option.id for option in next(c for c in table.columns if c.label == "Tags").options]
    values = {
        cid(table, "Customer"): "Zażółć  gęślą\n",
        cid(table, "Quantity"): 3,
        cid(table, "Total"): 19.5,
        cid(table, "Paid"): False,
        cid(table, "Due"): "2026-10-01",
        cid(table, "Placed"): "2026-09-21T10:00:00+02:00",
        cid(table, "Status"): str(status),
        cid(table, "Tags"): [str(tag) for tag in tags],
    }

    written = await service.create_record(ctx, table.id, RecordCreate(values=values))

    stored = (await service.get_record(ctx, table.id, written.record.id)).values
    assert stored[cid(table, "Placed")] == "2026-09-21T08:00:00.000000+00:00"
    assert stored == {**values, cid(table, "Placed"): "2026-09-21T08:00:00.000000+00:00"}


async def test_an_update_changes_named_cells_bumps_the_revision_and_keeps_history(db):
    service, ctx, table, _org = await _setup(db)
    customer, quantity = cid(table, "Customer"), cid(table, "Quantity")
    written = await service.create_record(
        ctx, table.id, RecordCreate(values={customer: "Acme", quantity: 1})
    )

    changed = await service.update_record(
        ctx,
        table.id,
        written.record.id,
        RecordUpdate(expected_revision=1, values={quantity: 2, customer: None}),
    )

    assert changed.record.revision == 2 and not changed.created
    assert changed.record.values == {quantity: 2}
    assert changed.record.updated_at is not None
    history = (
        await db.scalars(
            select(VirtualTableRecordHistory).order_by(VirtualTableRecordHistory.revision)
        )
    ).all()
    assert [h.operation for h in history] == ["create", "update"]
    assert history[1].before == {customer: "Acme", quantity: 1}
    assert history[1].after == {quantity: 2}
    assert await _count(db, VirtualTableOutbox) == 1


@pytest.mark.security
async def test_a_stale_revision_is_a_typed_conflict_and_the_record_is_untouched(db):
    service, ctx, table, _org = await _setup(db)
    quantity = cid(table, "Quantity")
    written = await service.create_record(ctx, table.id, RecordCreate(values={quantity: 1}))
    await service.update_record(
        ctx, table.id, written.record.id, RecordUpdate(expected_revision=1, values={quantity: 2})
    )

    with pytest.raises(RevisionConflictError) as raised:
        await service.update_record(
            ctx,
            table.id,
            written.record.id,
            RecordUpdate(expected_revision=1, values={quantity: 99}),
        )
    with pytest.raises(RevisionConflictError):
        await service.delete_record(ctx, table.id, written.record.id, expected_revision=1)

    assert raised.value.status_code == 409
    assert raised.value.details == {
        "record_id": written.record.id,
        "expected_revision": 1,
        "current_revision": 2,
    }
    assert (await service.get_record(ctx, table.id, written.record.id)).values == {quantity: 2}


async def test_a_delete_removes_the_record_and_keeps_its_history(db):
    service, ctx, table, _org = await _setup(db)
    customer = cid(table, "Customer")
    written = await service.create_record(ctx, table.id, RecordCreate(values={customer: "Acme"}))

    await service.delete_record(ctx, table.id, written.record.id, expected_revision=1)

    with pytest.raises(NotFoundError):
        await service.get_record(ctx, table.id, written.record.id)
    with pytest.raises(NotFoundError):
        await service.delete_record(ctx, table.id, written.record.id, expected_revision=1)
    history = (
        await db.scalars(
            select(VirtualTableRecordHistory).order_by(VirtualTableRecordHistory.revision)
        )
    ).all()
    assert [h.operation for h in history] == ["create", "delete"]
    assert history[1].before == {customer: "Acme"} and history[1].after is None


async def test_an_upsert_creates_then_requires_the_revision_to_update(db):
    service, ctx, table, _org = await _setup(db)
    customer = cid(table, "Customer")

    first = await service.upsert_record(
        ctx, table.id, "A-1", RecordUpsert(values={customer: "Acme"})
    )
    assert first.created and first.record.revision == 1 and first.record.external_id == "A-1"

    with pytest.raises(RevisionRequiredError) as missing:
        await service.upsert_record(ctx, table.id, "A-1", RecordUpsert(values={customer: "Acme 2"}))
    assert missing.value.status_code == 428
    assert missing.value.details == {"record_id": first.record.id, "current_revision": 1}

    with pytest.raises(RevisionConflictError):
        await service.upsert_record(
            ctx, table.id, "A-1", RecordUpsert(values={customer: "x"}, expected_revision=7)
        )

    second = await service.upsert_record(
        ctx, table.id, "A-1", RecordUpsert(values={customer: "Acme 2"}, expected_revision=1)
    )
    assert not second.created
    assert second.record.id == first.record.id and second.record.revision == 2
    assert await _count(db, VirtualTableRecord) == 1
    assert await _count(db, VirtualTableOutbox) == 1


async def test_an_updated_record_does_not_emit_a_second_created_event(db):
    service, ctx, table, _org = await _setup(db)
    written = await service.create_record(ctx, table.id, RecordCreate(values={}))
    await service.update_record(
        ctx, table.id, written.record.id, RecordUpdate(expected_revision=1, values={})
    )
    assert await _count(db, VirtualTableOutbox) == 1


async def _seed(service, ctx, table, rows):
    quantity, customer = cid(table, "Quantity"), cid(table, "Customer")
    for external_id, name, qty in rows:
        values = {customer: name}
        if qty is not None:
            values[quantity] = qty
        await service.create_record(
            ctx, table.id, RecordCreate(external_id=external_id, values=values)
        )


async def test_a_listing_is_ordered_and_a_page_never_repeats_or_skips_a_record(db):
    service, ctx, table, _org = await _setup(db)
    await _seed(service, ctx, table, [(f"r{i}", f"c{i}", i % 3) for i in range(7)])
    quantity = cid(table, "Quantity")

    by_quantity = RecordSort(by=quantity, direction="desc")
    everything = await service.list_records(ctx, table.id, RecordQuery(sort=by_quantity, limit=100))
    pages = []
    for skip in (0, 3, 6):
        page = await service.list_records(
            ctx, table.id, RecordQuery(sort=by_quantity, skip=skip, limit=3)
        )
        pages.extend(item.id for item in page.items)
    again = await service.list_records(ctx, table.id, RecordQuery(sort=by_quantity, limit=100))

    assert pages == [item.id for item in everything.items] == [item.id for item in again.items]
    assert len(set(pages)) == 7
    quantities = [item.values[quantity] for item in everything.items]
    assert quantities == sorted(quantities, reverse=True)
    first = await service.list_records(ctx, table.id, RecordQuery(limit=3))
    assert first.has_more is True and (first.skip, first.limit) == (0, 3)
    last = await service.list_records(ctx, table.id, RecordQuery(skip=6, limit=3))
    assert last.has_more is False and len(last.items) == 1


async def test_records_without_a_value_sort_last_in_either_direction(db):
    service, ctx, table, _org = await _setup(db)
    await _seed(service, ctx, table, [("a", "a", 5), ("b", "b", None), ("c", "c", 1)])
    quantity = cid(table, "Quantity")

    for direction, expected in (("asc", [1, 5, None]), ("desc", [5, 1, None])):
        page = await service.list_records(
            ctx, table.id, RecordQuery(sort=RecordSort(by=quantity, direction=direction))
        )
        assert [item.values.get(quantity) for item in page.items] == expected


async def test_the_default_order_is_creation_time_then_id(db):
    """Inside one transaction every `now()` is equal, so the record id decides."""
    service, ctx, table, _org = await _setup(db)
    await _seed(service, ctx, table, [("a", "a", 1), ("b", "b", 1), ("c", "c", 1)])

    default = await service.list_records(ctx, table.id)
    keys = [(item.created_at, item.id) for item in default.items]
    assert keys == sorted(keys)


async def _ids(service, ctx, table, *filters) -> set[str]:
    page = await service.list_records(ctx, table.id, RecordQuery(filters=list(filters)))
    return {item.external_id for item in page.items}


async def test_typed_filters_compare_numbers_dates_times_text_booleans_and_options(db):
    service, ctx, table, _org = await _setup(db)
    status = next(c for c in table.columns if c.label == "Status")
    tags = next(c for c in table.columns if c.label == "Tags")
    rows = [
        (
            "a",
            {
                "Customer": "Acme Ltd",
                "Quantity": 1,
                "Total": 10.5,
                "Paid": True,
                "Due": "2026-01-01",
                "Placed": "2026-01-01T10:00:00Z",
                "Status": str(status.options[0].id),
                "Tags": [str(tags.options[0].id)],
            },
        ),
        (
            "b",
            {
                "Customer": "50% off_Co",
                "Quantity": 5,
                "Total": 99,
                "Paid": False,
                "Due": "2026-06-01",
                "Placed": "2026-06-01T10:00:00Z",
                "Status": str(status.options[1].id),
                "Tags": [],
            },
        ),
        ("c", {}),
    ]
    for external_id, cells in rows:
        await service.create_record(
            ctx,
            table.id,
            RecordCreate(
                external_id=external_id, values={cid(table, k): v for k, v in cells.items()}
            ),
        )

    def where(label, op, value):
        return RecordFilter(
            column_id=next(c.id for c in table.columns if c.label == label), op=op, value=value
        )

    assert await _ids(service, ctx, table, where("Quantity", "gte", 5)) == {"b"}
    assert await _ids(service, ctx, table, where("Quantity", "eq", 1)) == {"a"}
    assert await _ids(service, ctx, table, where("Quantity", "in", [1, 5])) == {"a", "b"}
    assert await _ids(service, ctx, table, where("Quantity", "ne", 1)) == {"b"}
    assert await _ids(service, ctx, table, where("Total", "lt", 50.25)) == {"a"}
    assert await _ids(service, ctx, table, where("Paid", "eq", False)) == {"b"}
    assert await _ids(service, ctx, table, where("Due", "gt", "2026-03-01")) == {"b"}
    assert await _ids(service, ctx, table, where("Due", "lte", "2026-01-01")) == {"a"}
    assert await _ids(service, ctx, table, where("Placed", "lt", "2026-03-01T00:00:00+00:00")) == {
        "a"
    }
    assert await _ids(service, ctx, table, where("Customer", "contains", "acme")) == {"a"}
    assert await _ids(service, ctx, table, where("Customer", "contains", "%")) == {"b"}
    assert await _ids(service, ctx, table, where("Customer", "contains", "f_C")) == {"b"}
    assert await _ids(service, ctx, table, where("Customer", "contains", "_")) == {"b"}
    assert await _ids(service, ctx, table, where("Customer", "starts_with", "Acme")) == {"a"}
    assert await _ids(service, ctx, table, where("Customer", "eq", "Acme Ltd")) == {"a"}
    assert await _ids(service, ctx, table, where("Customer", "in", ["Acme Ltd", "x"])) == {"a"}
    assert await _ids(service, ctx, table, where("Status", "eq", str(status.options[1].id))) == {
        "b"
    }
    assert await _ids(service, ctx, table, where("Status", "in", [str(status.options[0].id)])) == {
        "a"
    }
    assert await _ids(service, ctx, table, where("Tags", "contains", str(tags.options[0].id))) == {
        "a"
    }
    assert await _ids(service, ctx, table, where("Quantity", "is_null", True)) == {"c"}
    assert await _ids(service, ctx, table, where("Quantity", "is_null", False)) == {"a", "b"}
    assert await _ids(
        service, ctx, table, where("Quantity", "gte", 1), where("Paid", "eq", True)
    ) == {"a"}


async def _found(service, ctx, table, search, *filters) -> set[str]:
    page = await service.list_records(
        ctx, table.id, RecordQuery(search=search, filters=list(filters))
    )
    return {item.external_id for item in page.items}


async def test_a_search_reads_text_and_the_labels_of_the_options_a_record_holds(db):
    service, ctx, table, _org = await _setup(db)
    status = next(c for c in table.columns if c.label == "Status")
    tags = next(c for c in table.columns if c.label == "Tags")
    rows = {
        "a": {
            "Customer": "Acme Ltd",
            "Status": str(status.options[0].id),
            "Tags": [str(tags.options[0].id)],
        },
        "b": {
            "Customer": "Globex",
            "Status": str(status.options[1].id),
            "Tags": [str(tags.options[1].id)],
        },
        "c": {"Customer": "100% cotton"},
        "d": {},
    }
    for external_id, cells in rows.items():
        await service.create_record(
            ctx,
            table.id,
            RecordCreate(
                external_id=external_id, values={cid(table, k): v for k, v in cells.items()}
            ),
        )
    quantity = next(c.id for c in table.columns if c.label == "Quantity")

    assert await _found(service, ctx, table, "ACME") == {"a"}
    assert await _found(service, ctx, table, "ship") == {"b"}  # Status "Shipped"
    assert await _found(service, ctx, table, "rus") == {"a"}  # Tags "Rush"
    assert await _found(service, ctx, table, "o") == {"a", "b", "c"}  # "Open", "Globex", "cotton"
    assert await _found(service, ctx, table, "%") == {"c"}
    assert await _found(service, ctx, table, "nowhere") == set()
    assert await _found(service, ctx, table, "   ") == {"a", "b", "c", "d"}
    assert await _found(
        service, ctx, table, "o", RecordFilter(column_id=quantity, op="is_null", value=True)
    ) == {"a", "b", "c"}


async def test_a_search_skips_archived_columns_and_finds_nothing_with_nothing_to_read(db):
    service, ctx, table, _org = await _setup(db)
    await _seed(service, ctx, table, [("a", "Acme", 1)])
    keep = [
        column(c.label, c.type, id=c.id)
        for c in table.columns
        if c.type not in ("text", "single_select", "multi_select")
    ]
    await service.update_schema(ctx, table.id, SchemaUpdate(expected_version=1, columns=keep))

    assert await _found(service, ctx, table, "acme") == set()


async def test_a_count_matches_the_filters_and_search_and_stops_at_its_cap(db, monkeypatch):
    service, ctx, table, _org = await _setup(db)
    await _seed(
        service, ctx, table, [(f"r{i}", f"Acme {i}" if i < 3 else "Globex", i) for i in range(5)]
    )
    quantity = next(c.id for c in table.columns if c.label == "Quantity")

    everything = await service.count_records(ctx, table.id, RecordCountQuery())
    acme = await service.count_records(ctx, table.id, RecordCountQuery(search="acme"))
    narrowed = await service.count_records(
        ctx,
        table.id,
        RecordCountQuery(
            search="acme", filters=[RecordFilter(column_id=quantity, op="gte", value=1)]
        ),
    )
    assert (everything.count, acme.count, narrowed.count) == (5, 3, 2)
    assert not everything.capped

    monkeypatch.setattr(records_module, "MAX_COUNT", 4)
    capped = await service.count_records(ctx, table.id, RecordCountQuery())
    exact = await service.count_records(ctx, table.id, RecordCountQuery(search="acme"))
    assert (capped.count, capped.capped) == (4, True)
    assert (exact.count, exact.capped) == (3, False)


@pytest.mark.security
async def test_a_count_refuses_a_filter_the_table_cannot_answer_and_counts_only_its_tenant(db):
    service, ctx, table, _org = await _setup(db)
    await _seed(service, ctx, table, [("a", "Acme", 1)])
    other_owner = await make_user(db)
    other = ctx_for(other_owner, await make_org(db, owner=other_owner))

    with pytest.raises(InvalidQueryError):
        await service.count_records(
            ctx,
            table.id,
            RecordCountQuery(filters=[RecordFilter(column_id=uuid.uuid4(), op="eq", value=1)]),
        )
    with pytest.raises(NotFoundError):
        await service.count_records(other, table.id, RecordCountQuery())


@pytest.mark.security
async def test_a_filter_or_sort_the_table_cannot_answer_is_a_typed_refusal(db):
    service, ctx, table, _org = await _setup(db)
    quantity = next(c.id for c in table.columns if c.label == "Quantity")
    tags = next(c.id for c in table.columns if c.label == "Tags")
    cases = [
        (
            RecordQuery(filters=[RecordFilter(column_id=uuid.uuid4(), op="eq", value=1)]),
            "filters.0.column_id",
        ),
        (
            RecordQuery(filters=[RecordFilter(column_id=quantity, op="contains", value="1")]),
            "filters.0",
        ),
        (
            RecordQuery(filters=[RecordFilter(column_id=quantity, op="eq", value="one")]),
            "filters.0",
        ),
        (RecordQuery(sort=RecordSort(by="nonsense")), "sort.by"),
        (RecordQuery(sort=RecordSort(by=str(uuid.uuid4()))), "sort.by"),
        (RecordQuery(sort=RecordSort(by=str(tags))), "sort.by"),
    ]
    for query, field in cases:
        with pytest.raises(InvalidQueryError) as raised:
            await service.list_records(ctx, table.id, query)
        assert raised.value.details["fields"][0]["field"] == field


async def test_records_written_before_a_column_was_archived_can_still_be_filtered_on_it(db):
    service, ctx, table, _org = await _setup(db)
    await _seed(service, ctx, table, [("a", "a", 1), ("b", "b", 2)])
    keep = [
        column(
            c.label,
            c.type,
            id=c.id,
            options=[OptionInput(id=o.id, label=o.label) for o in c.options],
        )
        for c in table.columns
        if c.label != "Quantity"
    ]
    await service.update_schema(ctx, table.id, SchemaUpdate(expected_version=1, columns=keep))
    quantity = next(c.id for c in table.columns if c.label == "Quantity")

    page = await service.list_records(
        ctx, table.id, RecordQuery(filters=[RecordFilter(column_id=quantity, op="gt", value=1)])
    )
    assert [item.external_id for item in page.items] == ["b"]


@pytest.mark.security
async def test_a_viewer_reads_but_only_an_edit_grant_lets_them_write(db):
    service, ctx, table, org = await _setup(db)
    written = await service.create_record(ctx, table.id, RecordCreate(external_id="A-1", values={}))
    colleague = await make_user(db)
    viewer = ctx_for(colleague, org, "viewer")
    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=colleague.id,
        resource_type=TABLE.key,
        resource_id=table.id,
        level=GrantLevel.READ,
    )

    assert (await service.get_record(viewer, table.id, written.record.id)).external_id == "A-1"
    assert (await service.list_records(viewer, table.id)).items
    with pytest.raises(NotFoundError):
        await service.create_record(viewer, table.id, RecordCreate(values={}))
    with pytest.raises(NotFoundError):
        await service.delete_record(viewer, table.id, written.record.id, expected_revision=1)

    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=colleague.id,
        resource_type=TABLE.key,
        resource_id=table.id,
        level=GrantLevel.EDIT,
    )
    await service.create_record(viewer, table.id, RecordCreate(values={}))


@pytest.mark.security
async def test_another_organization_cannot_read_or_write_a_table_even_as_an_owner(db):
    service, ctx, table, _org = await _setup(db)
    written = await service.create_record(ctx, table.id, RecordCreate(external_id="A-1", values={}))
    outsider = await make_user(db)
    intruder = ctx_for(outsider, await make_org(db, owner=outsider), "owner")

    calls = [
        service.get_record(intruder, table.id, written.record.id),
        service.get_record_by_external_id(intruder, table.id, "A-1"),
        service.record_exists(intruder, table.id, "A-1"),
        service.list_records(intruder, table.id),
        service.create_record(intruder, table.id, RecordCreate(values={})),
        service.update_record(
            intruder, table.id, written.record.id, RecordUpdate(expected_revision=1, values={})
        ),
        service.upsert_record(intruder, table.id, "A-1", RecordUpsert(values={})),
        service.delete_record(intruder, table.id, written.record.id, expected_revision=1),
    ]
    for call in calls:
        with pytest.raises(NotFoundError):
            await call
    assert await _count(db, VirtualTableRecord) == 1
    assert (await service.get_record(ctx, table.id, written.record.id)).revision == 1


@pytest.mark.security
async def test_a_record_id_from_another_table_is_not_found_through_this_one(db):
    service, ctx, table, _org = await _setup(db)
    other = await service.create_table(
        ctx, TableCreate(name="Other", columns=[column("A", "text")])
    )
    written = await service.create_record(ctx, table.id, RecordCreate(values={}))

    with pytest.raises(NotFoundError):
        await service.get_record(ctx, other.id, written.record.id)
    with pytest.raises(NotFoundError):
        await service.delete_record(ctx, other.id, written.record.id, expected_revision=1)


async def test_a_record_filled_from_a_whole_number_default_can_be_sorted_and_filtered(db):
    service, ctx, _table, _org = await _setup(db)
    table = await service.create_table(
        ctx, TableCreate(name="Counts", columns=[column("N", "integer", default=3.0)])
    )
    n = table.columns[0].id
    written = await service.create_record(ctx, table.id, RecordCreate(values={}))

    listed = await service.list_records(
        ctx,
        table.id,
        RecordQuery(
            sort=RecordSort(by=str(n)),
            filters=[RecordFilter(column_id=n, op="eq", value=3)],
        ),
    )

    assert written.record.values == {str(n): 3}
    assert [item.id for item in listed.items] == [written.record.id]


async def test_an_explicit_null_on_create_stays_empty_while_an_omitted_cell_takes_the_default(db):
    service, ctx, _table, _org = await _setup(db)
    table = await service.create_table(
        ctx, TableCreate(name="Defaults", columns=[column("Country", "text", default="PL")])
    )
    country = str(table.columns[0].id)

    omitted = await service.create_record(ctx, table.id, RecordCreate(values={}))
    cleared = await service.create_record(ctx, table.id, RecordCreate(values={country: None}))

    assert omitted.record.values == {country: "PL"}
    assert cleared.record.values == {}


@pytest.mark.parametrize("stamp", ["0001-01-01T00:00:00+02:00", "9999-12-31T23:59:59-02:00"])
async def test_a_timestamp_out_of_range_is_a_typed_refusal_for_a_cell_a_filter_and_a_default(
    db, stamp
):
    service, ctx, table, _org = await _setup(db)
    placed = next(c.id for c in table.columns if c.label == "Placed")

    with pytest.raises(InvalidRecordError):
        await service.create_record(ctx, table.id, RecordCreate(values={str(placed): stamp}))
    with pytest.raises(InvalidQueryError):
        await service.list_records(
            ctx,
            table.id,
            RecordQuery(filters=[RecordFilter(column_id=placed, op="lt", value=stamp)]),
        )
    with pytest.raises(InvalidSchemaError):
        await service.create_table(
            ctx, TableCreate(name="Late", columns=[column("At", "datetime", default=stamp)])
        )


@pytest.mark.parametrize(
    "bad",
    [
        "a" + chr(0) + "b",
        "x" * 256,
        "a\nb",
        "a\rb",
        "",
    ],
)
async def test_the_service_refuses_a_bad_external_id_itself_not_through_the_database(db, bad):
    """Agent tools and workflow nodes call the service, so its limits cannot live on the routes."""
    service, ctx, table, _org = await _setup(db)

    calls = [
        service.upsert_record(ctx, table.id, bad, RecordUpsert(values={})),
        service.record_exists(ctx, table.id, bad),
        service.get_record_by_external_id(ctx, table.id, bad),
    ]
    for call in calls:
        with pytest.raises(InvalidRecordError) as raised:
            await call
        assert raised.value.details["fields"][0]["field"] == "external_id"
    assert await _count(db, VirtualTableRecord) == 0


@pytest.mark.parametrize("bad", ["k" * 129, "a" + chr(0) + "b", "a\nb", ""])
async def test_the_service_refuses_a_bad_operation_key_on_every_write(db, bad):
    service, ctx, table, _org = await _setup(db)
    written = await service.create_record(ctx, table.id, RecordCreate(values={}))

    calls = [
        service.create_record(ctx, table.id, RecordCreate(values={}), operation_key=bad),
        service.update_record(
            ctx,
            table.id,
            written.record.id,
            RecordUpdate(expected_revision=1, values={}),
            operation_key=bad,
        ),
        service.upsert_record(ctx, table.id, "A-1", RecordUpsert(values={}), operation_key=bad),
        service.delete_record(
            ctx, table.id, written.record.id, expected_revision=1, operation_key=bad
        ),
    ]
    for call in calls:
        with pytest.raises(InvalidRecordError) as raised:
            await call
        assert raised.value.details["fields"][0]["field"] == "operation_key"
    assert await _count(db, VirtualTableRecord) == 1


async def test_the_longest_permitted_external_id_and_operation_key_are_accepted(db):
    service, ctx, table, _org = await _setup(db)

    written = await service.upsert_record(
        ctx, table.id, "x" * 255, RecordUpsert(values={}), operation_key="k" * 128
    )

    assert written.created
    assert await service.record_exists(ctx, table.id, "x" * 255)


async def test_a_lone_surrogate_is_a_typed_refusal_for_a_cell_a_filter_and_a_default(db):
    """Each of these reached PostgreSQL and came back as a 500."""
    service, ctx, table, _org = await _setup(db)
    customer = next(c.id for c in table.columns if c.label == "Customer")
    bad = "a" + chr(0xD800)

    with pytest.raises(InvalidRecordError):
        await service.create_record(ctx, table.id, RecordCreate(values={str(customer): bad}))
    with pytest.raises(InvalidQueryError):
        await service.list_records(
            ctx,
            table.id,
            RecordQuery(filters=[RecordFilter(column_id=customer, op="contains", value=bad)]),
        )
    with pytest.raises(InvalidSchemaError):
        await service.create_table(
            ctx, TableCreate(name="Notes", columns=[column("Note", "text", default=bad)])
        )
    assert await _count(db, VirtualTableRecord) == 0


async def test_a_surrogate_in_a_sort_or_a_select_value_is_a_typed_refusal(db):
    """These are bare strings pydantic lets through; neither reaches the database."""
    service, ctx, table, _org = await _setup(db)
    status = cid(table, "Status")
    bad = "a" + chr(0xD800)

    with pytest.raises(InvalidQueryError):
        await service.list_records(ctx, table.id, RecordQuery(sort=RecordSort(by=bad)))
    with pytest.raises(InvalidRecordError):
        await service.create_record(ctx, table.id, RecordCreate(values={status: bad}))
    with pytest.raises(InvalidRecordError):
        await service.create_record(ctx, table.id, RecordCreate(values={cid(table, "Tags"): [bad]}))


# -- reading a page query ------------------------------------------------------


def _deadline() -> ReadDeadline:
    return ReadDeadline(60, 2_000)


async def _read(service, ctx, bound, named, **limits):
    return await service.read_bound(
        ctx,
        table_id=bound.table_id,
        columns=bound.columns,
        filters=bound.config.filters,
        sort=bound.config.sort,
        column_ids=named,
        shape=shaper(bound.columns, named),
        max_records=limits.get("max_records", 1_000),
        max_bytes=limits.get("max_bytes", 4 * 1024 * 1024),
        deadline=_deadline(),
    )


def _spy(monkeypatch, name):
    """Wrap one repository read, recording each call's arguments and what it returned."""
    real = getattr(virtual_table_repo, name)
    calls: list[tuple[tuple, dict, object]] = []

    async def spy(*args, **kwargs):
        result = await real(*args, **kwargs)
        calls.append((args, kwargs, result))
        return result

    monkeypatch.setattr(virtual_table_repo, name, spy)
    return calls


async def test_read_bound_stops_at_the_record_cap_and_says_so(db):
    service, ctx, table, _org = await _setup(db)
    customer = uuid.UUID(cid(table, "Customer"))
    ids = await insert_rows(db, table, [{str(customer): f"C{n}"} for n in range(1_001)])
    bound = await bound_view(db, ctx, table.id)

    capped = await _read(service, ctx, bound, [customer], max_records=1_000)
    whole = await _read(service, ctx, bound, [customer], max_records=1_001)

    assert capped.stopped_by == "records"
    assert [record["id"] for record in capped.records] == [str(i) for i in ids[:1_000]]
    assert len(capped.sizes) == 1_000 and capped.bytes == sum(capped.sizes)
    assert whole.stopped_by is None and len(whole.records) == 1_001


async def test_read_bound_stops_at_the_byte_budget_measured_on_shaped_records(db):
    service, ctx, _table, _org = await _setup(db)
    label = "L" * 64
    kinds = await service.create_table(
        ctx,
        TableCreate(
            name="Kinds",
            columns=[column("Kind", "single_select", options=[OptionInput(label=label)])],
        ),
    )
    kind = kinds.columns[0]
    option = str(kind.options[0].id)
    await insert_rows(db, kinds, [{str(kind.id): option} for _ in range(10)])
    bound = await bound_view(db, ctx, kinds.id)
    one = shaped_size({"id": str(uuid.uuid4()), "Kind": label})
    raw = await virtual_table_repo.list_record_sizes(
        db,
        table_id=kinds.id,
        organization_id=ctx.organization_id,
        filters=[],
        search=None,
        sort=SortClause(direction="asc"),
        limit=10,
        keys=[str(kind.id)],
    )
    max_bytes = 3 * one + one // 2
    # Measured on the stored option ids, more than three would fit.
    assert sum(size for _id, size in raw[:4]) <= max_bytes

    read = await _read(service, ctx, bound, [kind.id], max_bytes=max_bytes)

    assert read.stopped_by == "bytes"
    assert [record["Kind"] for record in read.records] == [label] * 3
    assert read.sizes == [shaped_size(record) for record in read.records] == [one] * 3
    assert read.bytes == 3 * one <= max_bytes


async def test_read_bound_never_loads_unnamed_cells(db, monkeypatch):
    service, ctx, _table, _org = await _setup(db)
    table = await service.create_table(
        ctx,
        TableCreate(
            name="Notes",
            columns=[
                column("Name", "text"),
                column("Quantity", "integer"),
                column("Blob", "long_text"),
                column("Double", "formula", formula="{Quantity} * 2"),
            ],
        ),
    )
    name, quantity, blob, double = (
        uuid.UUID(cid(table, label)) for label in ("Name", "Quantity", "Blob", "Double")
    )
    await insert_rows(db, table, [{str(name): "Atlas", str(quantity): 4, str(blob): "x" * 900_000}])
    bound = await bound_view(db, ctx, table.id)
    calls = _spy(monkeypatch, "get_record_cells_by_ids")

    read = await _read(service, ctx, bound, [name, double])

    assert read.records[0]["Name"] == "Atlas" and read.records[0]["Double"] == 8
    [(_args, _kwargs, cells)] = calls
    assert [set(cell.values) for cell in cells] == [{str(name), str(quantity)}]


async def test_read_bound_does_not_fetch_rows_past_the_budget(db, monkeypatch):
    service, ctx, table, _org = await _setup(db)
    customer = uuid.UUID(cid(table, "Customer"))
    ids = await insert_rows(db, table, [{str(customer): "y" * 1_000} for _ in range(50)])
    bound = await bound_view(db, ctx, table.id)
    calls = _spy(monkeypatch, "get_record_cells_by_ids")

    read = await _read(service, ctx, bound, [customer], max_bytes=5_000)

    fetched = [record_id for args, _kwargs, _cells in calls for record_id in args[1]]
    assert read.stopped_by == "bytes"
    assert fetched == ids[: len(fetched)] and len(fetched) <= 4
    assert [record["id"] for record in read.records] == [str(i) for i in fetched]
    calls.clear()
    none_fit = await _read(service, ctx, bound, [customer], max_bytes=500)
    assert (none_fit.records, none_fit.stopped_by, calls) == ([], "bytes", [])


async def test_read_bound_runs_the_view_query_once(db, monkeypatch):
    service, ctx, table, _org = await _setup(db)
    customer = uuid.UUID(cid(table, "Customer"))
    await insert_rows(db, table, [{str(customer): f"C{n}"} for n in range(450)])
    bound = await bound_view(db, ctx, table.id)
    calls = _spy(monkeypatch, "list_record_sizes")
    statements: list[str] = []

    def capture(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        statements.append(statement)

    sync_engine = db.get_bind()
    event.listen(sync_engine, "before_cursor_execute", capture)
    try:
        read = await _read(service, ctx, bound, [customer], max_records=400)
    finally:
        event.remove(sync_engine, "before_cursor_execute", capture)

    assert read.stopped_by == "records" and len(read.records) == 400
    [(_args, kwargs, _sizes)] = calls
    assert kwargs["limit"] == 401
    assert not [statement for statement in statements if "OFFSET" in statement.upper()]


async def test_read_bound_applies_the_query_filters_and_sort(db):
    service, ctx, table, _org = await _setup(db)
    customer, quantity = (uuid.UUID(cid(table, label)) for label in ("Customer", "Quantity"))
    for name, count in (("Acme", 5), ("Beta", 9), ("Acorn", 3), ("Acme small", 1)):
        await service.create_record(
            ctx,
            table.id,
            RecordCreate(values={str(customer): name, str(quantity): count}),
        )
    config = TableViewConfig(
        filters=[
            RecordFilter(column_id=quantity, op="gt", value=1),
            RecordFilter(column_id=customer, op="starts_with", value="Ac"),
        ],
        sort=RecordSort(by=str(quantity), direction="desc"),
    )
    bound = await bound_view(db, ctx, table.id, config)

    read = await _read(service, ctx, bound, [customer, quantity])
    listed = await service.list_records(
        ctx, table.id, RecordQuery(filters=config.filters, sort=config.sort)
    )

    assert [(record["Customer"], record["Quantity"]) for record in read.records] == [
        ("Acme", 5),
        ("Acorn", 3),
    ]
    assert [record["id"] for record in read.records] == [str(item.id) for item in listed.items]
    none_match = [RecordFilter(column_id=customer, op="eq", value="zz")]
    nothing = await bound_view(db, ctx, table.id, config.model_copy(update={"filters": none_match}))
    empty = await _read(service, ctx, nothing, [customer])
    assert (empty.records, empty.bytes, empty.stopped_by) == ([], 0, None)


async def test_projected_cells_arrive_as_a_mapping(db):
    service, ctx, table, _org = await _setup(db)
    customer, quantity = (cid(table, label) for label in ("Customer", "Quantity"))
    [record_id] = await insert_rows(db, table, [{customer: "Acme", quantity: 2}])

    [cells] = await virtual_table_repo.get_record_cells_by_ids(
        db, [record_id], table_id=table.id, organization_id=ctx.organization_id, keys=[customer]
    )
    sizes = await virtual_table_repo.get_record_sizes_by_ids(
        db, [record_id], table_id=table.id, organization_id=ctx.organization_id, keys=[customer]
    )

    assert cells.values == {customer: "Acme"}
    assert RecordRead.model_validate(cells).values == {customer: "Acme"}
    assert sizes == {record_id: len('{"' + customer + '": "Acme"}')}


async def test_record_write_source_is_server_metadata_and_keeps_the_original_creator(db):
    from dataclasses import replace

    from app.db.models.api_key import ApiKey
    from app.services.virtual_tables.record_sources import from_agent

    service, ctx, table, org = await _setup(db)
    customer = cid(table, "Customer")
    created = await service.create_record(ctx, table.id, RecordCreate(values={customer: "Acme"}))
    assert created.record.created_source.kind == "user"
    assert created.record.created_source.id == ctx.user_id
    key = ApiKey(
        organization_id=org.id,
        user_id=ctx.user_id,
        name="CRM sync",
        prefix="source-key",
        key_hash="hash",
        scopes=[],
        internal=False,
    )
    db.add(key)
    await db.flush()
    updated = await service.update_record(
        replace(ctx, api_key_id=key.id),
        table.id,
        created.record.id,
        RecordUpdate(expected_revision=created.record.revision, values={customer: "Acme Ltd"}),
    )
    assert updated.record.created_source == created.record.created_source
    assert updated.record.updated_source.kind == "api"
    assert updated.record.updated_source.name == "CRM sync"
    assert updated.record.updated_source.id == key.id
    assert updated.record.updated_by == ctx.user_id
    with from_agent(None):
        by_agent = await service.update_record(
            ctx,
            table.id,
            updated.record.id,
            RecordUpdate(
                expected_revision=updated.record.revision, values={customer: "Acme Group"}
            ),
        )
    assert by_agent.record.updated_source.kind == "agent"
    assert by_agent.record.created_source == created.record.created_source
    reread = await service.get_record(ctx, table.id, created.record.id)
    assert reread.updated_source == by_agent.record.updated_source


@pytest.mark.security
async def test_briefing_activity_obeys_mutes_grant_revocation_and_tenant(db):
    from datetime import UTC, datetime, timedelta

    since = datetime.now(UTC) - timedelta(days=1)
    service, owner, table, org = await _setup(db)
    written = await service.create_record(
        owner, table.id, RecordCreate(values={cid(table, "Customer"): "Private contract"})
    )
    colleague = await make_user(db)
    viewer = ctx_for(colleague, org, "viewer")
    other = ctx_for(colleague, await make_org(db, owner=colleague))
    await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=colleague.id,
        resource_type=TABLE.key,
        resource_id=table.id,
        level=GrantLevel.READ,
    )
    page = await service.briefing_activity(
        viewer, as_of=datetime.now(UTC), since=since, muted=set()
    )
    assert page.complete and [item.id for item in page.items] == [written.record.id]
    assert page.items[0].title == "Private contract"
    await service.create_record(
        owner, table.id, RecordCreate(values={cid(table, "Customer"): "Newer activity"})
    )
    saved = {written.record.id}
    reopened = await service.briefing_activity(
        viewer, as_of=datetime.now(UTC), since=since, muted=set(), record_ids=saved
    )
    assert [item.id for item in reopened.items] == [written.record.id]
    assert not (
        await service.briefing_activity(
            viewer, as_of=datetime.now(UTC), since=since, muted={table.id}
        )
    ).items
    assert not (
        await service.briefing_activity(other, as_of=datetime.now(UTC), since=since, muted=set())
    ).items
    await resource_grant_repo.revoke(
        db,
        organization_id=org.id,
        subject_user_id=colleague.id,
        resource_type=TABLE.key,
        resource_id=table.id,
    )
    assert not (
        await service.briefing_activity(
            viewer, as_of=datetime.now(UTC), since=since, muted=set(), record_ids=saved
        )
    ).items


async def test_day_notices_a_stalled_private_task_once_and_skips_closed_tasks(db):
    from datetime import UTC, datetime, timedelta

    from app.schemas.task import TaskCreate
    from app.services.tasks import TaskService

    service, ctx, _table, _org = await _setup(db)
    tasks = TaskService(db)
    active = await tasks.create(ctx, TaskCreate(title="Pending work", status="in_progress"))
    closed = await tasks.create(ctx, TaskCreate(title="Completed work", status="done"))
    now = datetime.now(UTC)
    first = await service.briefing_activity(
        ctx, since=now - timedelta(hours=1), as_of=now, muted=set()
    )
    assert closed.id not in {row.id for row in first.items}
    future = now + timedelta(days=3, hours=1)
    stale = await service.briefing_activity(
        ctx, since=future - timedelta(days=1), as_of=future, muted=set()
    )
    assert [row.id for row in stale.items if row.stalled] == [active.id]
    following = await service.briefing_activity(
        ctx, since=future, as_of=future + timedelta(days=1), muted=set()
    )
    assert not following.items
