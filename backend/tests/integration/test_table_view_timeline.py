"""Timeline views against a real database: saving, range reads, markers and self-links."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.repositories import table_view_repo
from app.schemas.table_view import (
    TableViewConfig,
    TableViewCreate,
    TableViewUpdate,
    TimelineConfig,
)
from app.schemas.virtual_table import (
    OptionInput,
    RecordCreate,
    RecordFilter,
    RecordUpdate,
    SchemaUpdate,
    TableCreate,
    TableRead,
)
from app.services.virtual_tables import TableViewService, VirtualTableService
from app.services.virtual_tables import timeline as timeline_module
from app.services.virtual_tables.exceptions import InvalidQueryError
from tests.integration.virtual_table_support import column, ctx_for, make_org, make_user

pytestmark = pytest.mark.anyio

_FROM = datetime(2026, 10, 1, tzinfo=UTC)
_TO = datetime(2027, 1, 1, tzinfo=UTC)


def _id(table: TableRead, label: str) -> uuid.UUID:
    return next(column.id for column in table.columns if column.label == label)


async def _roadmap(tables: VirtualTableService, ctx: AuthContext) -> TableRead:
    """A roadmap whose "Blocked by" links to the roadmap itself."""
    table = await tables.create_table(
        ctx,
        TableCreate(
            name=f"Roadmap {uuid.uuid4().hex[:6]}",
            visibility="org",
            columns=[
                column("Name", "text"),
                column("Start", "date"),
                column("End", "date"),
                column(
                    "Status",
                    "single_select",
                    options=[
                        OptionInput(label="On track", color="green"),
                        OptionInput(label="At risk", color="yellow"),
                    ],
                ),
                column("Done", "number"),
            ],
        ),
    )
    return await tables.update_schema(
        ctx,
        table.id,
        SchemaUpdate(
            expected_version=table.schema_version,
            columns=[
                *(
                    column(
                        c.label,
                        c.type,
                        id=c.id,
                        options=[
                            OptionInput(id=o.id, label=o.label, color=o.color) for o in c.options
                        ],
                    )
                    for c in table.columns
                ),
                column("Blocked by", "link", link_table_id=table.id),
                column("Release", "boolean"),
            ],
        ),
    )


async def _add(
    tables: VirtualTableService, ctx: AuthContext, table: TableRead, **cells: object
) -> uuid.UUID:
    values = {str(_id(table, label.replace("_", " "))): value for label, value in cells.items()}
    return (await tables.create_record(ctx, table.id, RecordCreate(values=values))).record.id


def _config(table: TableRead, **fields: object) -> TableViewConfig:
    chosen = {"start_field": _id(table, "Start"), "end_field": _id(table, "End"), **fields}
    return TableViewConfig(timeline=TimelineConfig.model_validate(chosen))


async def _setup(db: AsyncSession):
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    tables = VirtualTableService(db)
    views = TableViewService(db)
    table = await _roadmap(tables, ctx)
    return tables, views, ctx, org, table


async def _view(views: TableViewService, ctx: AuthContext, table: TableRead, **fields: object):
    return await views.create_view(
        ctx,
        table.id,
        TableViewCreate(name="Roadmap", kind="timeline", config=_config(table, **fields)),
    )


async def test_a_timeline_view_is_saved_with_a_dependency_on_its_own_table(db):
    _tables, views, ctx, _org, table = await _setup(db)
    config = _config(
        table,
        title_field=_id(table, "Name"),
        status_field=_id(table, "Status"),
        progress_field=_id(table, "Done"),
        dependency_field=_id(table, "Blocked by"),
        line_field=_id(table, "Release"),
        scale="quarter",
    )

    created = await views.create_view(
        ctx, table.id, TableViewCreate(name="Roadmap", kind="timeline", config=config)
    )

    assert created.kind == "timeline"
    assert created.config.timeline == config.timeline
    assert (await views.get_view(ctx, table.id, created.id)).config.timeline == config.timeline


async def test_a_timeline_column_that_does_not_fit_is_refused_on_save_and_on_change(db):
    _tables, views, ctx, _org, table = await _setup(db)
    with pytest.raises(InvalidQueryError, match="this same table"):
        await _view(views, ctx, table, dependency_field=_id(table, "Name"))
    view = await _view(views, ctx, table)

    with pytest.raises(InvalidQueryError, match="yes/no"):
        await views.update_view(
            ctx,
            table.id,
            view.id,
            TableViewUpdate(config=_config(table, line_field=_id(table, "Done"))),
        )


async def test_bars_markers_and_records_without_an_end_are_read_apart(db):
    tables, views, ctx, _org, table = await _setup(db)
    blocker = await _add(tables, ctx, table, Name="Design", Start="2026-09-20", End="2026-10-05")
    await _add(
        tables,
        ctx,
        table,
        Name="Build",
        Start="2026-10-06",
        End="2026-11-30",
        Blocked_by=[str(blocker)],
    )
    await _add(tables, ctx, table, Name="Cut", End="2026-12-01", Release=True)
    await _add(tables, ctx, table, Name="Someday", Start="2026-11-01")
    await _add(tables, ctx, table, Name="Gone by", Start="2026-08-01", End="2026-09-30")
    await _add(tables, ctx, table, Name="Later", Start="2027-01-01", End="2027-02-01")
    await _add(tables, ctx, table, Name="Old cut", End="2026-09-30")
    view = await _view(
        views, ctx, table, title_field=_id(table, "Name"), dependency_field=_id(table, "Blocked by")
    )

    read = await views.read_timeline(ctx, table.id, view.id, start=_FROM, end=_TO)

    assert [(item.title, item.shape) for item in read.items] == [
        ("Design", "bar"),
        ("Build", "bar"),
        ("Cut", "marker"),
    ]
    build = read.items[1].record
    assert [linked.label for linked in build.links[str(_id(table, "Blocked by"))]] == ["Design"]
    assert [(item.title, item.shape) for item in read.unscheduled] == [("Someday", "unscheduled")]
    assert read.unscheduled_total == 1
    assert read.capped is False


async def test_records_blocking_each_other_are_read_once_each(db):
    tables, views, ctx, _org, table = await _setup(db)
    first = await _add(tables, ctx, table, Name="A", Start="2026-10-01", End="2026-10-10")
    second = await _add(
        tables, ctx, table, Name="B", Start="2026-10-05", End="2026-10-20", Blocked_by=[str(first)]
    )
    record = await tables.get_record(ctx, table.id, first)
    await tables.update_record(
        ctx,
        table.id,
        first,
        RecordUpdate(
            values={str(_id(table, "Blocked by")): [str(second)]},
            expected_revision=record.revision,
        ),
    )
    view = await _view(views, ctx, table, dependency_field=_id(table, "Blocked by"))

    read = await views.read_timeline(ctx, table.id, view.id, start=_FROM, end=_TO)

    blocked = str(_id(table, "Blocked by"))
    assert {
        item.record.id: [linked.id for linked in item.record.links[blocked]] for item in read.items
    } == {
        first: [second],
        second: [first],
    }


async def test_the_views_filters_narrow_every_part_and_more_than_the_cap_is_flagged(
    db, monkeypatch
):
    tables, views, ctx, _org, table = await _setup(db)
    for name in ("Keep", "Keep too", "Drop"):
        await _add(tables, ctx, table, Name=name, Start="2026-10-02", End="2026-10-03")
        await _add(tables, ctx, table, Name=name)
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Kept",
            kind="timeline",
            config=_config(table).model_copy(
                update={
                    "filters": [
                        RecordFilter(column_id=_id(table, "Name"), op="starts_with", value="Keep")
                    ]
                }
            ),
        ),
    )
    monkeypatch.setattr(timeline_module, "MAX_TIMELINE_RECORDS", 1)

    read = await views.read_timeline(ctx, table.id, view.id, start=_FROM, end=_TO)

    assert len(read.items) == 1 and read.capped is True
    assert read.unscheduled_total == 2


async def test_the_filters_and_search_on_screen_narrow_the_timeline_before_they_are_saved(db):
    tables, views, ctx, _org, table = await _setup(db)
    for name in ("Keep", "Drop"):
        await _add(tables, ctx, table, Name=name, Start="2026-10-02", End="2026-10-03")
        await _add(tables, ctx, table, Name=name)
    view = await _view(views, ctx, table)
    starts = RecordFilter(column_id=_id(table, "Name"), op="starts_with", value="Keep")

    filtered = await views.read_timeline(
        ctx, table.id, view.id, start=_FROM, end=_TO, filters=f"[{starts.model_dump_json()}]"
    )
    searched = await views.read_timeline(
        ctx, table.id, view.id, start=_FROM, end=_TO, search="drop"
    )

    assert (len(filtered.items), filtered.unscheduled_total) == (1, 1)
    assert (len(searched.items), searched.unscheduled_total) == (1, 1)


async def test_a_timeline_refuses_a_range_too_wide_or_a_view_of_another_kind(db):
    _tables, views, ctx, _org, table = await _setup(db)
    view = await _view(views, ctx, table)
    board = await views.create_view(ctx, table.id, TableViewCreate(name="All", kind="table"))

    with pytest.raises(InvalidQueryError, match="400 days"):
        await views.read_timeline(
            ctx, table.id, view.id, start=_FROM, end=datetime(2028, 1, 1, tzinfo=UTC)
        )
    with pytest.raises(InvalidQueryError, match="not a timeline"):
        await views.read_timeline(ctx, table.id, board.id, start=_FROM, end=_TO)


async def test_a_timeline_whose_end_column_no_longer_fits_asks_for_it_again(db):
    _tables, views, ctx, org, table = await _setup(db)
    stored = await table_view_repo.create(
        db,
        organization_id=org.id,
        table_id=table.id,
        owner_user_id=ctx.user_id,
        name="Stale",
        kind="timeline",
        visibility="private",
        config={
            "timeline": {
                "start_field": str(_id(table, "Start")),
                "end_field": str(_id(table, "Name")),
            }
        },
    )

    with pytest.raises(InvalidQueryError, match="start and end"):
        await views.read_timeline(ctx, table.id, stored.id, start=_FROM, end=_TO)


async def test_another_organizations_timeline_is_not_found(db):
    _tables, views, ctx, _org, table = await _setup(db)
    view = await _view(views, ctx, table)
    outsider = await make_user(db)
    other_org = await make_org(db, owner=outsider)

    with pytest.raises(NotFoundError):
        await views.read_timeline(
            ctx_for(outsider, other_org), table.id, view.id, start=_FROM, end=_TO
        )
