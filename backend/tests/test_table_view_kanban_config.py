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
