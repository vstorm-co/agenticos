"""A kanban view's rows, lane limits and sums as stored, checked and read (#3900)."""

import uuid

import pytest
from pydantic import ValidationError

from app.db.models.table_view import TableView
from app.schemas.table_view import KanbanConfig, TableViewConfig
from app.schemas.virtual_table import ColumnDef, OptionDef
from app.services.virtual_tables.exceptions import InvalidQueryError
from app.services.virtual_tables.table_views import (
    _live_config,
    _referenced_column_ids,
    check_kanban,
)

_TODO = OptionDef(id=uuid.uuid4(), label="To do")
_DOING = OptionDef(id=uuid.uuid4(), label="Doing")
_GONE = OptionDef(id=uuid.uuid4(), label="Parked", archived=True)


def _column(label: str, type_: str, *, archived: bool = False) -> ColumnDef:
    options = [_TODO, _DOING, _GONE] if label == "Status" else []
    return ColumnDef(id=uuid.uuid4(), label=label, type=type_, archived=archived, options=options)


def _board() -> dict[str, ColumnDef]:
    return {
        "status": _column("Status", "single_select"),
        "epic": _column("Epic", "single_select"),
        "owner": _column("Owner", "user"),
        "agent": _column("Agent", "agent"),
        "points": _column("Points", "integer"),
        "title": _column("Title", "text"),
        "people": _column("People", "multi_user"),
    }


def _config(columns: dict[str, ColumnDef], **kanban: object) -> TableViewConfig:
    return TableViewConfig(
        group_by=columns["status"].id, kanban=KanbanConfig.model_validate(kanban)
    )


def test_rows_limits_and_a_sum_that_fit_are_accepted_and_read_back_whole():
    columns = _board()
    config = _config(
        columns,
        swimlane_by=columns["epic"].id,
        column_limits={_DOING.id: 3},
        card_sum_field=columns["points"].id,
    )

    check_kanban(config, list(columns.values()))
    view = TableView(
        table_id=uuid.uuid4(), name="Sprint", kind="kanban", config=config.model_dump(mode="json")
    )
    read = _live_config(view, list(columns.values()))

    assert read.kanban == config.kanban
    assert _referenced_column_ids(view.config) == {
        columns["status"].id,
        columns["epic"].id,
        columns["points"].id,
    }


@pytest.mark.parametrize("owner", ["owner", "agent"])
def test_people_and_agents_can_be_rows(owner):
    columns = _board()

    check_kanban(_config(columns, swimlane_by=columns[owner].id), list(columns.values()))


@pytest.mark.parametrize(
    ("field", "name", "says"),
    [
        ("swimlane_by", "status", "other than the lanes' column"),
        ("swimlane_by", "people", "single select, person or agent"),
        ("swimlane_by", "title", "single select, person or agent"),
        ("card_sum_field", "title", "number, whole number or rating"),
    ],
)
def test_a_row_or_sum_column_that_does_not_fit_is_refused(field, name, says):
    columns = _board()

    with pytest.raises(InvalidQueryError, match=says) as refused:
        check_kanban(_config(columns, **{field: columns[name].id}), list(columns.values()))
    assert refused.value.details["fields"][0]["field"] == f"config.kanban.{field}"


def test_a_limit_on_a_lane_the_board_does_not_have_is_refused():
    columns = _board()

    for lane in (_GONE.id, uuid.uuid4()):
        with pytest.raises(InvalidQueryError, match="lane the board does not have"):
            check_kanban(_config(columns, column_limits={lane: 2}), list(columns.values()))


def test_a_board_without_its_block_needs_no_check():
    columns = _board()

    check_kanban(TableViewConfig(group_by=columns["status"].id), list(columns.values()))


def test_what_no_longer_fits_is_dropped_when_the_view_is_read():
    columns = _board()
    config = _config(
        columns,
        swimlane_by=columns["epic"].id,
        column_limits={_DOING.id: 3, _TODO.id: 5},
        card_sum_field=columns["points"].id,
    )
    view = TableView(
        table_id=uuid.uuid4(), name="Sprint", kind="kanban", config=config.model_dump(mode="json")
    )
    retyped = columns["points"].model_copy(update={"type": "text"})
    archived = columns["epic"].model_copy(update={"archived": True})
    status = columns["status"].model_copy(
        update={"options": [_TODO, _DOING.model_copy(update={"archived": True})]}
    )

    read = _live_config(view, [status, archived, retyped, columns["title"]])

    assert read.kanban == KanbanConfig(column_limits={_TODO.id: 5})


def test_without_its_lanes_column_a_board_keeps_no_limits():
    columns = _board()
    config = _config(columns, column_limits={_DOING.id: 3})
    view = TableView(
        table_id=uuid.uuid4(), name="Sprint", kind="kanban", config=config.model_dump(mode="json")
    )

    read = _live_config(view, [columns["status"].model_copy(update={"archived": True})])

    assert read.group_by is None
    assert read.kanban == KanbanConfig()


@pytest.mark.parametrize("limit", [0, 1000])
def test_a_limit_is_between_one_and_999(limit):
    with pytest.raises(ValidationError):
        KanbanConfig(column_limits={_TODO.id: limit})


def _sprint_board() -> dict[str, ColumnDef]:
    columns = _board()
    columns["sprint"] = ColumnDef(
        id=uuid.uuid4(), label="Sprint", type="link", link_table_id=uuid.uuid4()
    )
    return columns


def _sprint(columns: dict[str, ColumnDef], **changes: object) -> dict[str, object]:
    return {
        "link_field": columns["sprint"].id,
        "start_field": uuid.uuid4(),
        "end_field": uuid.uuid4(),
        "done_lanes": [_DOING.id],
        "assignee_field": columns["owner"].id,
        **changes,
    }


def test_a_sprint_board_that_fits_is_accepted_and_names_its_link_and_assignee():
    columns = _sprint_board()
    config = _config(columns, sprint=_sprint(columns))

    check_kanban(config, list(columns.values()))

    assert {columns["sprint"].id, columns["owner"].id} <= _referenced_column_ids(
        config.model_dump(mode="json")
    )


def test_a_sprint_board_needs_no_assignee_column():
    columns = _sprint_board()

    check_kanban(
        _config(columns, sprint=_sprint(columns, assignee_field=None)), list(columns.values())
    )


@pytest.mark.anyio
async def test_saving_a_sprint_board_refuses_a_link_it_cannot_follow_or_a_table_it_cannot_see():
    from unittest.mock import AsyncMock, MagicMock

    from app.core.exceptions import NotFoundError
    from app.services.virtual_tables import TableViewService

    columns = _sprint_board()
    config = _config(columns, sprint=_sprint(columns))
    service = TableViewService(MagicMock())
    service._load_table = AsyncMock(side_effect=NotFoundError(message="Table not found"))

    with pytest.raises(InvalidQueryError, match="linking to the sprints"):
        await service._check_sprint(MagicMock(), config, [columns["title"]])
    with pytest.raises(InvalidQueryError, match="cannot see the table"):
        await service._check_sprint(MagicMock(), config, list(columns.values()))


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"link_field": "title"}, "config.kanban.sprint.link_field"),
        ({"link_field": "missing"}, "config.kanban.sprint.link_field"),
        ({"assignee_field": "agent"}, "config.kanban.sprint.assignee_field"),
        ({"done_lanes": "gone"}, "config.kanban.sprint.done_lanes"),
    ],
)
def test_a_sprint_board_that_does_not_fit_is_refused_naming_the_field(change, field):
    columns = _sprint_board()
    ((name, pick),) = change.items()
    value: object = (
        [_GONE.id] if pick == "gone" else uuid.uuid4() if pick == "missing" else columns[pick].id
    )

    with pytest.raises(InvalidQueryError) as refused:
        check_kanban(
            _config(columns, sprint=_sprint(columns, **{name: value})), list(columns.values())
        )

    assert refused.value.details["fields"][0]["field"] == field


def test_a_sprint_needs_a_done_lane():
    columns = _sprint_board()
    with pytest.raises(ValidationError):
        KanbanConfig.model_validate({"sprint": _sprint(columns, done_lanes=[])})


def test_reading_a_sprint_board_drops_what_went_and_the_sprint_once_its_link_or_lanes_go():
    columns = _sprint_board()
    config = _config(columns, sprint=_sprint(columns, done_lanes=[_DOING.id, _TODO.id]))
    view = TableView(
        table_id=uuid.uuid4(), name="Sprint", kind="kanban", config=config.model_dump(mode="json")
    )
    owner_gone = {**columns, "owner": columns["owner"].model_copy(update={"archived": True})}
    status = columns["status"]
    todo_only = status.model_copy(update={"options": [_TODO]})

    kept = _live_config(view, list(owner_gone.values())).kanban
    assert kept is not None and kept.sprint is not None
    assert kept.sprint.assignee_field is None
    lanes = _live_config(view, list({**columns, "status": todo_only}.values())).kanban
    assert lanes is not None and lanes.sprint is not None
    assert lanes.sprint.done_lanes == [_TODO.id]
    no_lanes = status.model_copy(update={"options": [_GONE]})
    gone = _live_config(view, list({**columns, "status": no_lanes}.values())).kanban
    assert gone is not None and gone.sprint is None
    unlinked = {**columns, "sprint": columns["sprint"].model_copy(update={"archived": True})}
    dropped = _live_config(view, list(unlinked.values())).kanban
    assert dropped is not None and dropped.sprint is None


def test_the_sprints_dates_must_be_two_live_date_columns():
    from app.schemas.table_view import SprintConfig
    from app.services.virtual_tables.table_views import sprint_dates_problem

    start = ColumnDef(id=uuid.uuid4(), label="Start", type="date")
    end = ColumnDef(id=uuid.uuid4(), label="End", type="date")
    when = ColumnDef(id=uuid.uuid4(), label="When", type="datetime")

    def sprint(first: ColumnDef, last: ColumnDef) -> SprintConfig:
        return SprintConfig(
            link_field=uuid.uuid4(),
            start_field=first.id,
            end_field=last.id,
            done_lanes=[uuid.uuid4()],
        )

    assert sprint_dates_problem(sprint(start, end), [start, end]) is None
    assert sprint_dates_problem(sprint(start, start), [start, end]) is not None
    assert sprint_dates_problem(sprint(start, when), [start, when]) is not None
    archived = end.model_copy(update={"archived": True})
    assert sprint_dates_problem(sprint(start, end), [start, archived]) is not None
