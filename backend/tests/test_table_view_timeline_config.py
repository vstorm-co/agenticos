"""A timeline view's config as stored, checked and read: columns that fit, and those that no longer do."""

import uuid

import pytest
from pydantic import ValidationError

from app.db.models.table_view import TableView
from app.schemas.table_view import TableViewConfig, TimelineConfig
from app.schemas.virtual_table import ColumnDef, OptionDef
from app.services.virtual_tables.exceptions import InvalidQueryError
from app.services.virtual_tables.table_views import (
    _live_config,
    _referenced_column_ids,
    check_timeline,
)

_TABLE = uuid.uuid4()


def _column(
    label: str, type_: str, *, archived: bool = False, link_table_id: uuid.UUID | None = None
) -> ColumnDef:
    options = [OptionDef(id=uuid.uuid4(), label="A")] if type_ == "single_select" else []
    return ColumnDef(
        id=uuid.uuid4(),
        label=label,
        type=type_,
        archived=archived,
        options=options,
        link_table_id=link_table_id,
    )


def _plan() -> dict[str, ColumnDef]:
    return {
        "start": _column("Start", "date"),
        "end": _column("End", "date"),
        "title": _column("Name", "text"),
        "group": _column("Team", "single_select"),
        "status": _column("Status", "single_select"),
        "owner": _column("Owner", "user"),
        "progress": _column("Done", "number"),
        "blocked": _column("Blocked by", "link", link_table_id=_TABLE),
        "line": _column("Release", "boolean"),
        "at": _column("At", "datetime"),
        "other": _column("Elsewhere", "link", link_table_id=uuid.uuid4()),
    }


def _timeline(columns: dict[str, ColumnDef], **fields: str) -> TimelineConfig:
    chosen = {"start_field": "start", "end_field": "end", **fields}
    return TimelineConfig.model_validate({key: columns[name].id for key, name in chosen.items()})


def _view(timeline: TimelineConfig) -> TableView:
    return TableView(
        table_id=_TABLE,
        name="Roadmap",
        kind="timeline",
        config={"timeline": timeline.model_dump(mode="json")},
    )


_EVERY = {
    "title_field": "title",
    "group_by": "group",
    "status_field": "status",
    "owner_field": "owner",
    "progress_field": "progress",
    "dependency_field": "blocked",
    "line_field": "line",
}


def test_a_timeline_whose_columns_fit_is_accepted_and_read_back_whole():
    columns = _plan()
    timeline = _timeline(columns, **_EVERY)

    check_timeline(TableViewConfig(timeline=timeline), list(columns.values()), table_id=_TABLE)

    assert _live_config(_view(timeline), list(columns.values())).timeline == timeline


@pytest.mark.parametrize(
    ("field", "name", "says"),
    [
        ("end_field", "at", "date column, as the start is"),
        ("group_by", "title", "single select or link"),
        ("status_field", "group", None),
        ("status_field", "title", "single select column"),
        ("owner_field", "title", "person or agent"),
        ("progress_field", "title", "number"),
        ("dependency_field", "other", "this same table"),
        ("dependency_field", "title", "this same table"),
        ("line_field", "title", "yes/no"),
    ],
)
def test_a_column_of_the_wrong_kind_is_refused_by_name(field, name, says):
    columns = _plan()
    config = TableViewConfig(timeline=_timeline(columns, **{field: name}))

    if says is None:
        check_timeline(config, list(columns.values()), table_id=_TABLE)
        return
    with pytest.raises(InvalidQueryError) as raised:
        check_timeline(config, list(columns.values()), table_id=_TABLE)

    assert raised.value.details["fields"][0]["field"] == f"config.timeline.{field}"
    assert says in raised.value.message


def test_a_timeline_needs_its_block_and_a_live_date_start():
    columns = _plan()
    with pytest.raises(InvalidQueryError, match="start and end"):
        check_timeline(TableViewConfig(), list(columns.values()), table_id=_TABLE)
    with pytest.raises(InvalidQueryError, match="live date"):
        check_timeline(
            TableViewConfig(timeline=_timeline(columns, start_field="title")),
            list(columns.values()),
            table_id=_TABLE,
        )
    archived = {**columns, "title": columns["title"].model_copy(update={"archived": True})}
    with pytest.raises(InvalidQueryError, match="live column"):
        check_timeline(
            TableViewConfig(timeline=_timeline(columns, title_field="title")),
            list(archived.values()),
            table_id=_TABLE,
        )


def test_columns_that_no_longer_fit_are_dropped_when_read():
    columns = _plan()
    timeline = _timeline(columns, **_EVERY)
    retyped = {
        **columns,
        "status": columns["status"].model_copy(update={"type": "text", "options": []}),
        "line": columns["line"].model_copy(update={"archived": True}),
    }

    live = _live_config(_view(timeline), list(retyped.values())).timeline

    assert live == timeline.model_copy(update={"status_field": None, "line_field": None})


@pytest.mark.parametrize(
    ("change", "name"),
    [({"archived": True}, "start"), ({"type": "datetime"}, "end"), ({"archived": True}, "end")],
)
def test_without_a_live_start_and_a_matching_end_the_timeline_asks_again(change, name):
    columns = _plan()
    timeline = _timeline(columns)
    changed = {**columns, name: columns[name].model_copy(update=change)}

    assert _live_config(_view(timeline), list(changed.values())).timeline is None


def test_a_timeline_depends_on_every_column_it_draws_by():
    columns = _plan()
    timeline = _timeline(columns, **_EVERY)
    config: dict[str, object] = {"timeline": timeline.model_dump(mode="json")}

    assert _referenced_column_ids(config) == {
        columns[name].id for name in ("start", "end", *_EVERY.values())
    }


def test_a_timeline_refuses_the_same_column_for_start_and_end():
    same = uuid.uuid4()

    with pytest.raises(ValidationError, match="must differ"):
        TimelineConfig(start_field=same, end_field=same)
