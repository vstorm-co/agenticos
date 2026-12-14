"""A calendar view's config as stored and as read: archived columns, dependencies, layers."""

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.db.models.table_view import TableView
from app.schemas.table_view import CalendarConfig, CalendarTasksLayer, CalendarViewLayer
from app.schemas.virtual_table import ColumnDef, OptionDef, RecordRead
from app.services.virtual_tables.calendar import _colour
from app.services.virtual_tables.table_views import _live_config, _referenced_column_ids


def _column(label: str, type_: str, *, archived: bool = False) -> ColumnDef:
    options = [OptionDef(id=uuid.uuid4(), label="A")] if type_ == "single_select" else []
    return ColumnDef(id=uuid.uuid4(), label=label, type=type_, archived=archived, options=options)


def _view(config: dict[str, object]) -> TableView:
    return TableView(table_id=uuid.uuid4(), name="Plan", kind="calendar", config=config)


def test_a_calendar_keeps_its_live_columns_and_drops_the_rest():
    start, end, title, colour = (
        _column("Day", "date"),
        _column("Until", "date", archived=True),
        _column("Name", "text", archived=True),
        _column("Kind", "single_select"),
    )
    calendar = CalendarConfig(
        date_field=start.id,
        end_field=end.id,
        title_field=title.id,
        color_by=colour.id,
        layers=[CalendarTasksLayer()],
    )

    live = _live_config(
        _view({"calendar": calendar.model_dump(mode="json")}), [start, end, title, colour]
    )

    assert live.calendar == calendar.model_copy(update={"end_field": None, "title_field": None})


def test_an_end_or_colour_column_of_another_type_is_dropped():
    start, end, colour = _column("Day", "date"), _column("At", "datetime"), _column("Name", "text")
    calendar = CalendarConfig(date_field=start.id, end_field=end.id, color_by=colour.id)

    live = _live_config(_view({"calendar": calendar.model_dump(mode="json")}), [start, end, colour])

    assert live.calendar is not None
    assert live.calendar.end_field is None and live.calendar.color_by is None


@pytest.mark.parametrize("start", [_column("Day", "date", archived=True), _column("Day", "text")])
def test_without_a_live_date_start_the_calendar_asks_again(start):
    calendar = CalendarConfig(date_field=start.id)

    live = _live_config(_view({"calendar": calendar.model_dump(mode="json")}), [start])

    assert live.calendar is None


def test_a_calendar_depends_on_every_column_it_places_records_by():
    ids = [uuid.uuid4() for _ in range(4)]
    config = {
        "calendar": {
            "date_field": str(ids[0]),
            "end_field": str(ids[1]),
            "title_field": str(ids[2]),
            "color_by": str(ids[3]),
        }
    }

    assert _referenced_column_ids(config) == set(ids)
    assert _referenced_column_ids({"calendar": {"date_field": str(ids[0])}}) == {ids[0]}


def test_a_calendar_refuses_the_same_column_for_start_and_end_and_a_repeated_layer():
    column = uuid.uuid4()
    with pytest.raises(ValidationError):
        CalendarConfig(date_field=column, end_field=column)
    view = uuid.uuid4()
    with pytest.raises(ValidationError):
        CalendarConfig(
            date_field=column,
            layers=[CalendarViewLayer(view_id=view), CalendarViewLayer(view_id=view)],
        )
    with pytest.raises(ValidationError):
        CalendarConfig(date_field=column, layers=[CalendarTasksLayer(), CalendarTasksLayer()])


def test_an_option_without_a_colour_takes_a_tone_by_its_place():
    kind = ColumnDef(
        id=uuid.uuid4(),
        label="Kind",
        type="single_select",
        options=[
            OptionDef(id=uuid.uuid4(), label="Call"),
            OptionDef(id=uuid.uuid4(), label="Demo"),
            OptionDef(id=uuid.uuid4(), label="Trip", color="red"),
        ],
    )

    def colour_of(value: object) -> str | None:
        record = RecordRead(
            id=uuid.uuid4(),
            table_id=uuid.uuid4(),
            schema_version=1,
            values={str(kind.id): value},
            revision=1,
            created_at=datetime.now(UTC),
        )
        return _colour(record, [kind], kind.id)

    assert colour_of(str(kind.options[0].id)) == "blue"
    assert colour_of(str(kind.options[1].id)) == "green"
    assert colour_of(str(kind.options[2].id)) == "red"
    assert colour_of(str(uuid.uuid4())) is None


def test_a_sprint_or_timeline_depends_only_on_the_columns_it_names():
    link, start = uuid.uuid4(), uuid.uuid4()
    config = {
        "kanban": {"sprint": {"link_field": str(link), "assignee_field": None}},
        "timeline": {"start_field": str(start), "end_field": None},
    }

    assert _referenced_column_ids(config) == {link, start}
