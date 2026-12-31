"""Calendar views against a real database: saving, range reads and layers per viewer."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.group import Group, GroupMember
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.task_board import TaskLink
from app.repositories import table_view_repo
from app.schemas.table_view import (
    CalendarConfig,
    CalendarRunsLayer,
    CalendarTasksLayer,
    CalendarViewLayer,
    TableViewConfig,
    TableViewCreate,
    TableViewUpdate,
)
from app.schemas.task import BoardEnsure, TaskCreate
from app.schemas.virtual_table import (
    OptionInput,
    RecordCreate,
    RecordFilter,
    TableCreate,
    TableRead,
)
from app.services.authz.types import Credential, Execution, Principal
from app.services.tasks import TaskService
from app.services.virtual_tables import TableViewService, VirtualTableService
from app.services.virtual_tables import calendar as calendar_module
from app.services.virtual_tables.exceptions import InvalidQueryError
from tests.integration.virtual_table_support import column, ctx_for, make_org, make_user

pytestmark = pytest.mark.anyio

_MONTH = datetime(2026, 12, 1, tzinfo=UTC)
_NEXT = datetime(2027, 1, 1, tzinfo=UTC)


def _id(table: TableRead, label: str) -> uuid.UUID:
    return next(column.id for column in table.columns if column.label == label)


async def _events(tables: VirtualTableService, ctx: Principal, name: str = "Events") -> TableRead:
    return await tables.create_table(
        ctx,
        TableCreate(
            name=name,
            visibility="org",
            columns=[
                column("Name", "text"),
                column("Day", "date"),
                column("Until", "date"),
                column("At", "datetime"),
                column("Ends", "datetime"),
                column(
                    "Kind",
                    "single_select",
                    options=[OptionInput(label="Launch", color="red"), OptionInput(label="Call")],
                ),
                column("Notes", "long_text"),
            ],
        ),
    )


async def _add(
    tables: VirtualTableService, ctx: Principal, table: TableRead, **cells: object
) -> uuid.UUID:
    values = {str(_id(table, label)): value for label, value in cells.items()}
    return (await tables.create_record(ctx, table.id, RecordCreate(values=values))).record.id


def _config(table: TableRead, **calendar: object) -> TableViewConfig:
    fields = {"date_field": _id(table, "Day"), **calendar}
    return TableViewConfig(calendar=CalendarConfig.model_validate(fields))


async def _setup(db: AsyncSession):
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    tables = VirtualTableService(db)
    views = TableViewService(db)
    table = await _events(tables, ctx)
    return tables, views, ctx, owner, org, table


async def _member(db: AsyncSession, org_id: uuid.UUID, role: str = "member") -> Principal:
    user = await make_user(db)
    db.add(OrganizationMember(organization_id=org_id, user_id=user.id, role=role))
    await db.flush()
    return Principal(
        user_id=user.id,
        organization_id=org_id,
        active_member_role=role,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


async def test_a_calendar_view_is_saved_with_its_columns_and_read_back(db):
    _tables, views, ctx, _owner, _org, table = await _setup(db)
    config = _config(
        table,
        end_field=_id(table, "Until"),
        title_field=_id(table, "Name"),
        color_by=_id(table, "Kind"),
        mode="week",
        layers=[CalendarTasksLayer(), CalendarRunsLayer()],
    )

    created = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=config)
    )

    assert created.kind == "calendar"
    assert created.config.calendar == config.calendar
    assert (await views.get_view(ctx, table.id, created.id)).config.calendar == config.calendar


@pytest.mark.parametrize(
    ("fields", "path"),
    [
        ({}, "config.calendar"),
        ({"date_field": "Name"}, "config.calendar.date_field"),
        ({"end_field": "At"}, "config.calendar.end_field"),
        ({"color_by": "Name"}, "config.calendar.color_by"),
        ({"title_field": None}, None),
    ],
)
async def test_a_calendar_view_names_the_column_that_does_not_fit(db, fields, path):
    _tables, views, ctx, _owner, _org, table = await _setup(db)
    if not fields:
        config = TableViewConfig()
    else:
        resolved = {
            key: (_id(table, value) if isinstance(value, str) else value)
            for key, value in fields.items()
        }
        config = TableViewConfig(
            calendar=CalendarConfig.model_validate({"date_field": _id(table, "Day"), **resolved})
        )
    data = TableViewCreate(name="Plan", kind="calendar", config=config)

    if path is None:
        assert (await views.create_view(ctx, table.id, data)).kind == "calendar"
        return
    with pytest.raises(InvalidQueryError) as refused:
        await views.create_view(ctx, table.id, data)
    assert path in str(refused.value.details)


async def test_an_archived_or_unknown_title_column_is_refused(db):
    _tables, views, ctx, _owner, _org, table = await _setup(db)
    config = _config(table, title_field=uuid.uuid4())

    with pytest.raises(InvalidQueryError) as refused:
        await views.create_view(
            ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=config)
        )

    assert "config.calendar.title_field" in str(refused.value.details)


async def test_a_calendar_cannot_be_layered_under_itself(db):
    _tables, views, ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )

    with pytest.raises(InvalidQueryError):
        await views.update_view(
            ctx,
            table.id,
            view.id,
            TableViewUpdate(config=_config(table, layers=[CalendarViewLayer(view_id=view.id)])),
        )


async def test_a_stored_config_from_before_calendars_still_loads(db):
    _tables, views, ctx, owner, org, table = await _setup(db)
    stored = await table_view_repo.create(
        db,
        organization_id=org.id,
        table_id=table.id,
        owner_user_id=owner.id,
        name="Old",
        kind="table",
        visibility="private",
        config={"filters": [], "sort": {"by": "created_at", "direction": "asc"}},
    )

    read = await views.get_view(ctx, table.id, stored.id)

    assert read.config.calendar is None


async def test_a_date_calendar_reads_the_range_inclusively_and_counts_the_undated(db):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    first = await _add(tables, ctx, table, Name="First day", Day="2026-12-01", Kind=None)
    last = await _add(tables, ctx, table, Name="Last day", Day="2026-12-31")
    await _add(tables, ctx, table, Name="Before", Day="2026-11-30")
    await _add(tables, ctx, table, Name="After", Day="2027-01-01")
    await _add(tables, ctx, table, Name="Someday")
    await _add(tables, ctx, table, Name="Also someday")
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert {record.id for record in read.records} == {first, last}
    assert {record.title for record in read.records} == {"First day", "Last day"}
    assert read.undated == 2
    assert read.capped is False
    assert read.layers == []


async def test_the_filters_and_search_on_screen_narrow_the_calendar_before_they_are_saved(db):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    kept = await _add(tables, ctx, table, Name="Keep", Day="2026-12-02")
    searched = await _add(tables, ctx, table, Name="Acme call", Day="2026-12-03")
    await _add(tables, ctx, table, Name="Drop", Day="2026-12-04")
    await _add(tables, ctx, table, Name="Keep undated")
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )
    starts = RecordFilter(column_id=_id(table, "Name"), op="starts_with", value="Keep")

    filtered = await views.read_calendar(
        ctx, table.id, view.id, start=_MONTH, end=_NEXT, filters=f"[{starts.model_dump_json()}]"
    )
    found = await views.read_calendar(
        ctx, table.id, view.id, start=_MONTH, end=_NEXT, search="acme"
    )
    cleared = await views.read_calendar(
        ctx, table.id, view.id, start=_MONTH, end=_NEXT, filters="[]", search=""
    )
    with pytest.raises(InvalidQueryError, match="Not a list of record filters"):
        await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT, filters="{")

    assert ([record.id for record in filtered.records], filtered.undated) == ([kept], 1)
    assert [record.id for record in found.records] == [searched]
    assert len(cleared.records) == 3


async def test_a_multi_day_record_that_started_before_the_range_is_shown(db):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    spanning = await _add(tables, ctx, table, Name="Offsite", Day="2026-11-28", Until="2026-12-02")
    await _add(tables, ctx, table, Name="Done before", Day="2026-11-20", Until="2026-11-30")
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan", kind="calendar", config=_config(table, end_field=_id(table, "Until"))
        ),
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert [(record.id, record.start, record.end) for record in read.records] == [
        (spanning, "2026-11-28", "2026-12-02")
    ]


async def test_a_datetime_calendar_reads_a_half_open_range_and_names_by_its_columns(db):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    launch = next(option for option in table.columns if option.label == "Kind").options[0]
    inside = await _add(
        tables,
        ctx,
        table,
        At="2026-12-05T09:00:00+01:00",
        Notes="Board review",
        Kind=str(launch.id),
    )
    await _add(tables, ctx, table, At="2027-01-01T00:00:00Z", Notes="Next year")
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Times",
            kind="calendar",
            config=TableViewConfig(
                calendar=CalendarConfig(
                    date_field=_id(table, "At"),
                    end_field=_id(table, "Ends"),
                    title_field=_id(table, "Kind"),
                    color_by=_id(table, "Kind"),
                )
            ),
        ),
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert len(read.records) == 1
    record = read.records[0]
    assert record.id == inside
    assert record.title == "Launch"
    assert record.color == "red"
    assert record.start.startswith("2026-12-05T08:00:00")
    assert record.end is None


async def test_the_title_falls_back_to_the_first_text_and_then_to_nothing(db):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    await _add(tables, ctx, table, Day="2026-12-03")
    named = await _add(tables, ctx, table, Day="2026-12-04", Name="Named")
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    titles = {record.id: record.title for record in read.records}
    assert titles[named] == "Named"
    assert "" in titles.values()


async def test_the_views_own_filters_and_search_narrow_the_calendar(db):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    kept = await _add(tables, ctx, table, Name="Keep me", Day="2026-12-02")
    await _add(tables, ctx, table, Name="Drop", Day="2026-12-02")
    config = _config(table).model_copy(
        update={
            "filters": [RecordFilter(column_id=_id(table, "Name"), op="starts_with", value="Keep")],
            "search": "keep",
        }
    )
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=config)
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert [record.id for record in read.records] == [kept]


async def test_a_calendar_read_stops_at_its_cap_and_says_so(db, monkeypatch):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    monkeypatch.setattr(calendar_module, "MAX_CALENDAR_RECORDS", 3)
    monkeypatch.setattr(calendar_module, "_PAGE", 2)
    for day in range(1, 7):
        await _add(tables, ctx, table, Name=f"Day {day}", Day=f"2026-12-0{day}")
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert len(read.records) == 3
    assert read.capped is True


async def test_a_page_ending_exactly_at_the_cap_is_capped_only_when_more_follow(db, monkeypatch):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    monkeypatch.setattr(calendar_module, "MAX_CALENDAR_RECORDS", 2)
    monkeypatch.setattr(calendar_module, "_PAGE", 2)
    for day in range(1, 4):
        await _add(tables, ctx, table, Name=f"Day {day}", Day=f"2026-12-0{day}")
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert len(read.records) == 2
    assert read.capped is True


async def test_paging_reads_every_record_under_the_cap(db, monkeypatch):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    monkeypatch.setattr(calendar_module, "_PAGE", 2)
    for day in range(1, 6):
        await _add(tables, ctx, table, Name=f"Day {day}", Day=f"2026-12-0{day}")
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert len(read.records) == 5
    assert read.capped is False


@pytest.mark.parametrize(
    ("start", "end", "field"),
    [
        (datetime(2026, 12, 1), datetime(2026, 12, 2), "start"),  # noqa: DTZ001 - the refusal under test
        (_NEXT, _MONTH, "end"),
        (_MONTH, _MONTH + timedelta(days=63), "end"),
    ],
)
async def test_a_malformed_range_is_refused(db, start, end, field):
    _tables, views, ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )

    with pytest.raises(InvalidQueryError) as refused:
        await views.read_calendar(ctx, table.id, view.id, start=start, end=end)

    assert field in str(refused.value.details)


async def test_only_a_calendar_view_has_a_calendar(db):
    _tables, views, ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(ctx, table.id, TableViewCreate(name="Grid", kind="table"))

    with pytest.raises(InvalidQueryError):
        await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)


async def test_another_organizations_calendar_is_not_found(db):
    _tables, views, _ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(
        _ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )
    outsider = await make_user(db)
    other_org = await make_org(db, owner=outsider)

    with pytest.raises(NotFoundError):
        await views.read_calendar(
            ctx_for(outsider, other_org), table.id, view.id, start=_MONTH, end=_NEXT
        )


async def test_a_view_layer_shows_another_tables_calendar_only_to_who_may_read_it(db):
    tables, views, ctx, _owner, org, table = await _setup(db)
    other_table = await _events(tables, ctx, name="Releases")
    shipped = await _add(tables, ctx, other_table, Name="Ship", Day="2026-12-10")
    shared = await views.create_view(
        ctx,
        other_table.id,
        TableViewCreate(
            name="Releases", kind="calendar", visibility="shared", config=_config(other_table)
        ),
    )
    private = await views.create_view(
        ctx,
        other_table.id,
        TableViewCreate(name="Mine", kind="calendar", config=_config(other_table)),
    )
    grid = await views.create_view(
        ctx, other_table.id, TableViewCreate(name="Grid", kind="table", visibility="shared")
    )
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan",
            kind="calendar",
            visibility="shared",
            config=_config(
                table,
                layers=[
                    CalendarViewLayer(view_id=shared.id),
                    CalendarViewLayer(view_id=private.id),
                    CalendarViewLayer(view_id=grid.id),
                    CalendarViewLayer(view_id=uuid.uuid4()),
                ],
            ),
        ),
    )

    mine = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)
    assert [layer.available for layer in mine.layers] == [True, True, False, False]
    assert mine.layers[0].label == "Releases"
    assert [(item.record_id, item.table_id) for item in mine.layers[0].items] == [
        (shipped, other_table.id)
    ]

    colleague = await _member(db, org.id, role="admin")
    theirs = await views.read_calendar(colleague, table.id, view.id, start=_MONTH, end=_NEXT)
    assert [layer.available for layer in theirs.layers] == [True, False, False, False]
    assert theirs.layers[1].label == "" and theirs.layers[1].items == []


async def test_a_layer_on_an_archived_table_is_hidden(db):
    tables, views, ctx, _owner, _org, table = await _setup(db)
    other_table = await _events(tables, ctx, name="Old")
    other_view = await views.create_view(
        ctx,
        other_table.id,
        TableViewCreate(name="Old", kind="calendar", config=_config(other_table)),
    )
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan",
            kind="calendar",
            config=_config(table, layers=[CalendarViewLayer(view_id=other_view.id)]),
        ),
    )
    await tables.archive_table(ctx, other_table.id)

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert read.layers[0].available is False


async def test_a_self_layer_stored_before_the_check_is_hidden(db):
    _tables, views, ctx, _owner, _org, table = await _setup(db)
    view = await views.create_view(
        ctx, table.id, TableViewCreate(name="Plan", kind="calendar", config=_config(table))
    )
    stored = await table_view_repo.get(db, organization_id=ctx.organization_id, view_id=view.id)
    await table_view_repo.update(
        db,
        view=stored,
        update_data={
            "config": _config(table, layers=[CalendarViewLayer(view_id=view.id)]).model_dump(
                mode="json"
            )
        },
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert read.layers[0].available is False


async def test_my_tasks_shows_open_tasks_due_in_range_on_my_board_or_assigned_to_me(db):
    tables, views, ctx, _owner, org, table = await _setup(db)
    tasks = TaskService(db)
    due = datetime(2026, 12, 9, 15, tzinfo=UTC)
    mine = await tasks.create(ctx, TaskCreate(title="Write the brief", due_at=due))
    await tasks.create(ctx, TaskCreate(title="Done already", due_at=due, status="done"))
    await tasks.create(ctx, TaskCreate(title="Later", due_at=_NEXT + timedelta(days=3)))
    colleague = await _member(db, org.id, role="owner")
    await tasks.create(colleague, TaskCreate(title="Their own", due_at=due))
    shared = await tasks.create(
        colleague,
        TaskCreate(title="For you", due_at=due, scope="organization", assignee_user_id=ctx.user_id),
    )
    await tasks.create(colleague, TaskCreate(title="Not yours", due_at=due, scope="organization"))
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan", kind="calendar", config=_config(table, layers=[CalendarTasksLayer()])
        ),
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    layer = read.layers[0]
    assert layer.kind == "my_tasks" and layer.available
    assert {item.record_id for item in layer.items} == {mine.id, shared.id}
    assert {item.title for item in layer.items} == {"Write the brief", "For you"}
    assert layer.capped is False


async def test_my_tasks_skips_archived_boards_and_stops_at_its_limits(db, monkeypatch):
    tables, views, ctx, _owner, org, table = await _setup(db)
    tasks = TaskService(db)
    due = datetime(2026, 12, 9, 15, tzinfo=UTC)
    for index in range(3):
        await tasks.create(ctx, TaskCreate(title=f"Task {index}", due_at=due))
    colleague = await _member(db, org.id, role="owner")
    group_board = await tasks.ensure_board(colleague, BoardEnsure(scope="organization"))
    await tasks.create(
        colleague,
        TaskCreate(
            title="Archived", due_at=due, scope="organization", assignee_user_id=ctx.user_id
        ),
    )
    await tables.archive_table(colleague, group_board.table_id)
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan", kind="calendar", config=_config(table, layers=[CalendarTasksLayer()])
        ),
    )

    monkeypatch.setattr(calendar_module, "MAX_LAYER_ITEMS", 2)
    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)
    assert len(read.layers[0].items) == 2
    assert read.layers[0].capped is True

    monkeypatch.setattr(calendar_module, "MAX_LAYER_ITEMS", 300)
    monkeypatch.setattr(calendar_module, "MAX_TASK_BOARDS", 0)
    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)
    assert read.layers[0].items == []
    # Codex on #3959: boards left unread may hold a due task, so the empty layer is
    # incomplete, not complete.
    assert read.layers[0].capped is True


async def test_my_tasks_reads_past_earlier_tasks_it_does_not_show(db, monkeypatch):
    """Codex on #3959: closed and other people's tasks due first no longer use up the read."""
    _tables, views, ctx, _owner, org, table = await _setup(db)
    tasks = TaskService(db)
    colleague = await _member(db, org.id, role="owner")
    early = datetime(2026, 12, 2, 9, tzinfo=UTC)
    for index in range(3):
        await tasks.create(
            colleague,
            TaskCreate(title=f"Not yours {index}", due_at=early, scope="organization"),
        )
    mine = await tasks.create(
        colleague,
        TaskCreate(
            title="For you",
            due_at=datetime(2026, 12, 20, 9, tzinfo=UTC),
            scope="organization",
            assignee_user_id=ctx.user_id,
        ),
    )
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan", kind="calendar", config=_config(table, layers=[CalendarTasksLayer()])
        ),
    )
    monkeypatch.setattr(calendar_module, "_PAGE", 1)
    monkeypatch.setattr(calendar_module, "MAX_LAYER_ITEMS", 1)

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert [item.record_id for item in read.layers[0].items] == [mine.id]
    assert read.layers[0].capped is False

    monkeypatch.setattr(calendar_module, "MAX_TASK_ROWS", 2)
    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)
    assert (read.layers[0].items, read.layers[0].capped) == ([], True)


async def test_my_tasks_leaves_out_a_board_the_viewer_cannot_see(db):
    _tables, views, ctx, _owner, org, table = await _setup(db)
    colleague = await _member(db, org.id, role="owner")
    group = Group(organization_id=org.id, name="Delivery", created_by_user_id=colleague.user_id)
    db.add(group)
    await db.flush()
    db.add(GroupMember(group_id=group.id, user_id=colleague.user_id))
    await db.flush()
    await TaskService(db).create(
        colleague,
        TaskCreate(
            title="Group work",
            due_at=datetime(2026, 12, 9, tzinfo=UTC),
            scope="group",
            scope_id=group.id,
        ),
    )
    member = await _member(db, org.id)
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan",
            kind="calendar",
            visibility="shared",
            config=_config(table, layers=[CalendarTasksLayer()]),
        ),
    )

    read = await views.read_calendar(member, table.id, view.id, start=_MONTH, end=_NEXT)

    assert read.layers[0].items == []


async def test_my_tasks_checks_no_board_out_of_the_viewer_s_reach(db, monkeypatch):
    """#3959 review: each board in the organization cost a read before the limit counted it."""
    from app.services import task_access

    _tables, views, ctx, _owner, org, table = await _setup(db)
    tasks = TaskService(db)
    due = datetime(2026, 12, 9, 15, tzinfo=UTC)
    mine = await tasks.create(ctx, TaskCreate(title="Mine", due_at=due))
    group = Group(organization_id=org.id, name="Delivery", created_by_user_id=ctx.user_id)
    db.add(group)
    await db.flush()
    for _ in range(3):
        colleague = await _member(db, org.id, role="owner")
        await tasks.create(colleague, TaskCreate(title="Theirs", due_at=due))
    db.add(GroupMember(group_id=group.id, user_id=colleague.user_id))
    await db.flush()
    await tasks.create(
        colleague, TaskCreate(title="Group", due_at=due, scope="group", scope_id=group.id)
    )
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan", kind="calendar", config=_config(table, layers=[CalendarTasksLayer()])
        ),
    )
    checked: list[str] = []
    real = task_access.board_allows

    async def counted(db_, ctx_, board, perm):
        checked.append(board.scope_kind)
        return await real(db_, ctx_, board, perm)

    monkeypatch.setattr(task_access, "board_allows", counted)

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert [item.record_id for item in read.layers[0].items] == [mine.id]
    # Three colleagues' private boards and a group the viewer is not in: none checked.
    assert checked == ["private"]


async def test_my_tasks_checks_an_agent_board_and_leaves_it_out_without_its_grant(db):
    _tables, views, ctx, _owner, org, table = await _setup(db)
    colleague = await _member(db, org.id, role="owner")
    private = await _agent(db, org.id, colleague.user_id, visibility=Visibility.PRIVATE.value)
    await TaskService(db).create(
        colleague,
        TaskCreate(
            title="Agent work",
            due_at=datetime(2026, 12, 9, tzinfo=UTC),
            scope="agent",
            scope_id=private.id,
        ),
    )
    member = await _member(db, org.id)
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan",
            kind="calendar",
            visibility="shared",
            config=_config(table, layers=[CalendarTasksLayer()]),
        ),
    )

    read = await views.read_calendar(member, table.id, view.id, start=_MONTH, end=_NEXT)

    assert read.layers[0].items == []
    assert not read.layers[0].capped


async def _agent(db: AsyncSession, org_id: uuid.UUID, owner_id: uuid.UUID, **extra) -> Agent:
    agent = Agent(
        organization_id=org_id,
        owner_user_id=owner_id,
        created_by_user_id=owner_id,
        name=extra.pop("name", "Scout"),
        slug=f"scout-{uuid.uuid4().hex[:8]}",
        visibility=extra.pop("visibility", Visibility.ORG.value),
        draft_spec={},
        **extra,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _routine(db: AsyncSession, agent: Agent, user_id: uuid.UUID, **extra) -> AgentTrigger:
    trigger = AgentTrigger(
        organization_id=agent.organization_id,
        agent_id=agent.id,
        created_by_user_id=user_id,
        prompt="Check the news",
        schedule_kind="interval",
        interval_seconds=extra.pop("interval_seconds", 7 * 86400),
        next_fire_at=extra.pop("next_fire_at", datetime(2026, 12, 2, 9, tzinfo=UTC)),
        is_active=True,
        **extra,
    )
    db.add(trigger)
    await db.flush()
    return trigger


async def test_agent_runs_expand_routine_fires_in_range_with_what_the_viewer_may_do(db):
    _tables, views, ctx, owner, org, table = await _setup(db)
    agent = await _agent(db, org.id, owner.id)
    weekly = await _routine(db, agent, owner.id, name="Weekly news")
    await _routine(
        db,
        agent,
        owner.id,
        interval_seconds=86400,
        next_fire_at=datetime(2026, 12, 30, 9, tzinfo=UTC),
        ends_at=datetime(2026, 12, 30, 12, tzinfo=UTC),
    )
    await _routine(db, agent, owner.id, next_fire_at=_NEXT + timedelta(days=1))
    for minutes in (60, 120, 300):
        start = datetime(2026, 11, 1, tzinfo=UTC) + timedelta(days=minutes)
        db.add(
            AgentRun(
                organization_id=org.id,
                agent_id=agent.id,
                trigger_id=weekly.id,
                status="completed",
                surface="schedule",
                started_at=start,
                ended_at=start + timedelta(seconds=minutes),
            )
        )
    await db.flush()
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan", kind="calendar", config=_config(table, layers=[CalendarRunsLayer()])
        ),
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    layer = read.layers[0]
    weekly_fires = [item for item in layer.items if item.run and item.run.trigger_id == weekly.id]
    assert [item.start[:10] for item in weekly_fires] == [
        "2026-12-02",
        "2026-12-09",
        "2026-12-16",
        "2026-12-23",
        "2026-12-30",
    ]
    run = weekly_fires[0].run
    assert run is not None
    assert weekly_fires[0].title == "Weekly news"
    assert run.expected_seconds == 120
    assert run.can_run is True and run.can_move is False and run.task_id is None
    ending = [item for item in layer.items if item.run and item.run.trigger_id != weekly.id]
    # It ends at noon on the 30th, so the 31st's fire never happens.
    assert [item.start[:10] for item in ending] == ["2026-12-30"]
    assert ending[0].title == "Scout"
    assert ending[0].run is not None and ending[0].run.expected_seconds is None


async def test_agent_runs_hide_a_private_agents_routines_and_stop_at_the_layer_cap(db, monkeypatch):
    _tables, views, ctx, owner, org, table = await _setup(db)
    agent = await _agent(db, org.id, owner.id)
    await _routine(db, agent, owner.id, interval_seconds=3600)
    colleague = await _member(db, org.id)
    hidden = await _agent(db, org.id, colleague.user_id, visibility=Visibility.PRIVATE.value)
    await _routine(db, hidden, colleague.user_id)
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan",
            kind="calendar",
            visibility="shared",
            config=_config(table, layers=[CalendarRunsLayer()]),
        ),
    )

    member = await _member(db, org.id)
    monkeypatch.setattr(calendar_module, "MAX_LAYER_ITEMS", 5)
    read = await views.read_calendar(member, table.id, view.id, start=_MONTH, end=_NEXT)
    assert len(read.layers[0].items) == 5
    assert read.layers[0].capped is True
    assert {item.run.agent_id for item in read.layers[0].items if item.run} == {agent.id}

    viewer = await _member(db, org.id, role="viewer")
    seen = await views.read_calendar(viewer, table.id, view.id, start=_MONTH, end=_NEXT)
    assert all(item.run and item.run.can_run is False for item in seen.layers[0].items)


async def test_scheduled_task_work_links_its_task_and_stays_as_hidden_as_the_task(db):
    _tables, views, ctx, owner, org, table = await _setup(db)
    agent = await _agent(db, org.id, owner.id)
    tasks = TaskService(db)
    task = await tasks.create(ctx, TaskCreate(title="Research"))
    work = await _routine(
        db, agent, owner.id, one_shot=True, next_fire_at=datetime(2026, 12, 7, 8, tzinfo=UTC)
    )
    link = await db.get(TaskLink, task.id)
    assert link is not None
    link.trigger_id = work.id
    await db.flush()
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan",
            kind="calendar",
            visibility="shared",
            config=_config(table, layers=[CalendarRunsLayer()]),
        ),
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)
    [item] = read.layers[0].items
    assert item.run is not None
    assert item.run.task_id == task.id
    assert item.run.task_table_id == task.table_id
    assert item.run.can_move is True and item.run.one_shot is True
    assert item.record_id == task.id

    colleague = await _member(db, org.id, role="owner")
    theirs = await views.read_calendar(colleague, table.id, view.id, start=_MONTH, end=_NEXT)
    assert theirs.layers[0].items == []


async def test_a_one_off_routine_is_run_rather_than_moved_from_the_calendar(db):
    _tables, views, ctx, owner, org, table = await _setup(db)
    agent = await _agent(db, org.id, owner.id)
    await _routine(db, agent, owner.id, one_shot=True)
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan", kind="calendar", config=_config(table, layers=[CalendarRunsLayer()])
        ),
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    [item] = read.layers[0].items
    assert item.run is not None and item.run.can_run is True
    assert item.run.can_move is False and item.run.task_id is None


async def test_a_one_off_routine_stays_its_creators_on_a_shared_calendar(db):
    """Codex on #3959: a colleague who sees the agent still sees no one-shot of yours."""
    _tables, views, ctx, owner, org, table = await _setup(db)
    agent = await _agent(db, org.id, owner.id)
    await _routine(db, agent, owner.id, one_shot=True, name="Call the bank")
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan",
            kind="calendar",
            visibility="shared",
            config=_config(table, layers=[CalendarRunsLayer()]),
        ),
    )

    mine = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)
    assert [item.title for item in mine.layers[0].items] == ["Call the bank"]
    colleague = await _member(db, org.id, role="owner")
    theirs = await views.read_calendar(colleague, table.id, view.id, start=_MONTH, end=_NEXT)
    assert theirs.layers[0].items == []


async def test_scheduled_before_hides_routines_of_another_organization(db):
    _tables, views, ctx, owner, org, table = await _setup(db)
    stranger = await make_user(db)
    elsewhere = await make_org(db, owner=stranger)
    agent = await _agent(db, elsewhere.id, stranger.id)
    await _routine(db, agent, stranger.id)
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan", kind="calendar", config=_config(table, layers=[CalendarRunsLayer()])
        ),
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert read.layers[0].items == []


async def test_a_link_or_multi_select_title_reads_as_labels_and_an_empty_colour_is_none(db):
    tables, views, ctx, _owner, _org, _table = await _setup(db)
    people = await tables.create_table(
        ctx, TableCreate(name="People", columns=[column("Name", "text")])
    )
    ada = await _add(tables, ctx, people, Name="Ada")
    meetings = await tables.create_table(
        ctx,
        TableCreate(
            name="Meetings",
            columns=[
                column("Day", "date"),
                column("With", "link", link_table_id=people.id),
                column("Tags", "multi_select", options=[OptionInput(label="Board")]),
                column("Kind", "single_select", options=[OptionInput(label="Call")]),
            ],
        ),
    )
    board = next(item for item in meetings.columns if item.label == "Tags").options[0]
    linked = await _add(tables, ctx, meetings, Day="2026-12-03", With=[str(ada)])
    tagged = await _add(tables, ctx, meetings, Day="2026-12-04", Tags=[str(board.id)])
    unlinked = await _add(tables, ctx, meetings, Day="2026-12-05")

    async def titles(field: str) -> dict[uuid.UUID, tuple[str, str | None]]:
        view = await views.create_view(
            ctx,
            meetings.id,
            TableViewCreate(
                name=field,
                kind="calendar",
                config=TableViewConfig(
                    calendar=CalendarConfig(
                        date_field=_id(meetings, "Day"),
                        title_field=_id(meetings, field),
                        color_by=_id(meetings, "Kind"),
                    )
                ),
            ),
        )
        read = await views.read_calendar(ctx, meetings.id, view.id, start=_MONTH, end=_NEXT)
        return {record.id: (record.title, record.color) for record in read.records}

    by_link = await titles("With")
    assert by_link[linked] == ("Ada", None)
    assert by_link[unlinked] == ("", None)
    assert (await titles("Tags"))[tagged] == ("Board", None)


async def test_a_view_whose_start_column_is_gone_asks_for_one_again(db):
    _tables, views, ctx, owner, org, table = await _setup(db)
    stored = await table_view_repo.create(
        db,
        organization_id=org.id,
        table_id=table.id,
        owner_user_id=owner.id,
        name="Stale",
        kind="calendar",
        visibility="private",
        config={"calendar": {"date_field": str(uuid.uuid4())}},
    )

    assert (await views.get_view(ctx, table.id, stored.id)).config.calendar is None
    with pytest.raises(InvalidQueryError) as refused:
        await views.read_calendar(ctx, table.id, stored.id, start=_MONTH, end=_NEXT)
    assert "config.calendar" in str(refused.value.details)


async def test_a_routine_due_before_the_range_shows_only_its_fires_inside_it(db):
    _tables, views, ctx, owner, org, table = await _setup(db)
    agent = await _agent(db, org.id, owner.id)
    await _routine(db, agent, owner.id, next_fire_at=datetime(2026, 11, 28, 9, tzinfo=UTC))
    view = await views.create_view(
        ctx,
        table.id,
        TableViewCreate(
            name="Plan", kind="calendar", config=_config(table, layers=[CalendarRunsLayer()])
        ),
    )

    read = await views.read_calendar(ctx, table.id, view.id, start=_MONTH, end=_NEXT)

    assert [item.start[:10] for item in read.layers[0].items] == [
        "2026-12-05",
        "2026-12-12",
        "2026-12-19",
        "2026-12-26",
    ]
