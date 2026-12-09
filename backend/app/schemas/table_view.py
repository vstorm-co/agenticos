"""Schemas for a saved table view: a kept filter/sort/grouping over one table.

`config` reuses `RecordFilter`/`RecordSort` from `app/schemas/virtual_table.py`
directly - a saved view's config is literally a `RecordQuery` plus the two
console-only fields (`visible_columns`, `group_by`) that have no equivalent on a
raw record query. `visible_columns: None` means "all live columns", matching how
the table itself treats an absent column list.
"""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.virtual_table import (
    MAX_FILTERS,
    RecordFilter,
    RecordRead,
    RecordSort,
    SearchTerm,
)
from app.workflows.graph.model import jsonb_value_fits

ViewKind = Literal["table", "kanban", "list", "calendar", "timeline"]
ViewVisibility = Literal["private", "shared"]

ViewName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class _Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class _Request(_Schema):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    @model_validator(mode="after")
    def _stored_values_fit(self) -> Self:
        jsonb_value_fits(self)
        return self


SystemColumnKey = Literal["created_at", "updated_at", "created_by", "updated_by"]
ViewColumnKey = UUID | SystemColumnKey


class TableDisplay(_Request):
    """Presentation only: never changes stored cells, query order or the table schema."""

    column_order: list[ViewColumnKey] = Field(default_factory=list, max_length=500)
    hidden_system_columns: list[SystemColumnKey] = Field(default_factory=list, max_length=4)
    wrap_text: bool = False
    date_format: Literal["locale", "iso", "day_first", "month_first", "long"] = "locale"
    time_format: Literal["locale", "24h", "12h", "hidden"] = "locale"

    @model_validator(mode="after")
    def _unique_columns(self) -> Self:
        if len(self.column_order) != len(set(self.column_order)):
            raise ValueError("Column order must not contain duplicates")
        if len(self.hidden_system_columns) != len(set(self.hidden_system_columns)):
            raise ValueError("Hidden system columns must not contain duplicates")
        return self


CalendarMode = Literal["month", "week", "day"]
MAX_CALENDAR_LAYERS = 8


class CalendarViewLayer(_Request):
    """Another table's calendar view drawn under this one, read-only."""

    kind: Literal["view"] = "view"
    view_id: UUID


class CalendarTasksLayer(_Request):
    """The due dates of the viewer's own tasks, from the task boards they can see."""

    kind: Literal["my_tasks"] = "my_tasks"


class CalendarRunsLayer(_Request):
    """The next fires of the routines and the scheduled task work the viewer can see."""

    kind: Literal["agent_runs"] = "agent_runs"


CalendarLayer = Annotated[
    CalendarViewLayer | CalendarTasksLayer | CalendarRunsLayer, Field(discriminator="kind")
]


class CalendarConfig(_Request):
    """Which columns a calendar view places its records by. Never changes the data model."""

    date_field: UUID = Field(
        description="A live `date` or `datetime` column: where a record starts."
    )
    end_field: UUID | None = Field(
        default=None,
        description="A live column of the same type as `date_field`: where a multi-day record ends.",
    )
    title_field: UUID | None = Field(
        default=None, description="The column a record is titled by; null uses its first text."
    )
    color_by: UUID | None = Field(
        default=None, description="A live `single_select` column whose option colours the record."
    )
    mode: CalendarMode = "month"
    layers: list[CalendarLayer] = Field(default_factory=list, max_length=MAX_CALENDAR_LAYERS)

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if self.end_field is not None and self.end_field == self.date_field:
            raise ValueError("The end column must differ from the start column")
        keys = [
            layer.view_id if isinstance(layer, CalendarViewLayer) else layer.kind
            for layer in self.layers
        ]
        if len(keys) != len(set(keys)):
            raise ValueError("A layer must not be added twice")
        return self


TimelineScale = Literal["week", "month", "quarter"]


class TimelineConfig(_Request):
    """Which columns a timeline view draws its bars by. Never changes the data model."""

    start_field: UUID = Field(description="A live `date` or `datetime` column: where a bar starts.")
    end_field: UUID = Field(
        description="A live column of the start's type: where a bar ends. A record with only "
        "an end is a marker."
    )
    title_field: UUID | None = Field(
        default=None, description="The column a record is titled by; null uses its first text."
    )
    group_by: UUID | None = Field(
        default=None, description="A live `single_select` or `link` column the rows group by."
    )
    status_field: UUID | None = Field(
        default=None,
        description="A live `single_select` column shown beside each row; an option coloured "
        "yellow marks its records at risk.",
    )
    owner_field: UUID | None = Field(
        default=None, description="A live person or agent column shown beside each row."
    )
    progress_field: UUID | None = Field(
        default=None,
        description="A live `number`, `integer` or `rollup` column holding 0 to 100: how much "
        "of the bar is done.",
    )
    dependency_field: UUID | None = Field(
        default=None,
        description="A live `link` column to this same table naming what blocks a record.",
    )
    line_field: UUID | None = Field(
        default=None,
        description="A live `boolean` column: a marker with it set draws a line across the view.",
    )
    scale: TimelineScale = "month"

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if self.end_field == self.start_field:
            raise ValueError("The end column must differ from the start column")
        return self


MAX_COLUMN_LIMIT = 999


class KanbanConfig(_Request):
    """What a kanban view adds to its lanes. Never changes the data model."""

    swimlane_by: UUID | None = Field(
        default=None,
        description="A live `single_select`, `user` or `agent` column other than `group_by`: "
        "the board splits into one row of lanes per value.",
    )
    column_limits: dict[UUID, Annotated[int, Field(ge=1, le=MAX_COLUMN_LIMIT)]] = Field(
        default_factory=dict,
        max_length=100,
        description="How many records each lane holds before it is marked as over its limit, "
        "by the id of its `group_by` option.",
    )
    card_sum_field: UUID | None = Field(
        default=None,
        description="A live `number`, `integer` or `rating` column summed per lane and row.",
    )


class TableViewConfig(_Request):
    """What a saved view remembers: the same shape a `RecordQuery` filters with,
    plus the two fields only the console's own rendering needs."""

    display: TableDisplay = Field(default_factory=TableDisplay)
    filters: list[RecordFilter] = Field(default_factory=list, max_length=MAX_FILTERS)
    search: SearchTerm | None = Field(default=None, description="As a `RecordQuery`'s.")
    sort: RecordSort = Field(default_factory=RecordSort)
    visible_columns: list[UUID] | None = Field(
        default=None, description="`null` means every live column."
    )
    group_by: UUID | None = Field(
        default=None, description="A live `single_select` column. Required for a kanban view."
    )
    calendar: CalendarConfig | None = Field(
        default=None,
        description="Where a calendar view places its records. Required to save a calendar view.",
    )
    timeline: TimelineConfig | None = Field(
        default=None,
        description="What a timeline view draws its bars by. Required to save a timeline view.",
    )
    kanban: KanbanConfig | None = Field(
        default=None,
        description="A kanban view's rows, lane limits and sums; null shows lanes only.",
    )


class TableViewCreate(_Request):
    name: ViewName
    kind: ViewKind
    visibility: ViewVisibility = "private"
    config: TableViewConfig = Field(default_factory=TableViewConfig)


class TableViewUpdate(_Request):
    """All fields optional; an absent field leaves it unchanged. `config` replaces
    the whole blob when sent, the same all-or-nothing shape `SchemaUpdate` uses."""

    name: ViewName | None = None
    visibility: ViewVisibility | None = None
    config: TableViewConfig | None = None


class TableViewRead(_Schema):
    id: UUID
    table_id: UUID
    owner_user_id: UUID
    name: str
    kind: ViewKind
    visibility: ViewVisibility
    config: TableViewConfig
    can_manage: bool = Field(
        description="Whether this caller may rename or reconfigure this view: its owner, "
        "or a caller whose `tables:edit` scope is `ALL`, while holding `tables:edit` on "
        "the table. Changing its `visibility` is its owner's alone (`owner_user_id`)."
    )
    can_delete: bool = Field(
        description="Whether this caller may delete this view: its owner, or a caller whose "
        "`tables:edit` scope is `ALL`. Unlike `can_manage`, it does not need `tables:edit` "
        "on the table, so an owner who lost edit access can still remove their views."
    )
    created_at: datetime
    updated_at: datetime | None = None


class TableViewList(_Schema):
    items: list[TableViewRead]
    total: int


class CalendarRecord(_Schema):
    """One record placed on the calendar: its id, revision, title and where it falls."""

    id: UUID
    revision: int
    title: str
    start: str = Field(description="The start cell as stored: `YYYY-MM-DD` or an ISO timestamp.")
    end: str | None = Field(default=None, description="The end cell, when the view has one.")
    color: str | None = Field(default=None, description="The colour of its `color_by` option.")


class CalendarAgentRun(_Schema):
    """What the card of an agent-run chip says, and what the viewer may do about it."""

    trigger_id: UUID
    agent_id: UUID
    agent_name: str
    agent_slug: str | None = None
    agent_has_avatar: bool = False
    agent_avatar_color: int | None = None
    one_shot: bool
    expected_seconds: int | None = Field(
        default=None, description="The median length of its last runs; null before it has run."
    )
    task_id: UUID | None = Field(default=None, description="The task whose work this run is.")
    task_table_id: UUID | None = None
    can_run: bool = Field(description="Whether the viewer may start it now.")
    can_move: bool = Field(
        description="Whether the viewer may move this run: a task's scheduled work, by changing "
        "the task's start, which needs edit access to its board. A routine's fires follow its "
        "schedule and are changed on the routine."
    )


class CalendarLayerItem(_Schema):
    """One read-only entry of a layer: a record of another table, a task or an agent run."""

    id: str
    title: str
    start: str
    end: str | None = None
    color: str | None = None
    table_id: UUID | None = Field(default=None, description="The table to open it in.")
    record_id: UUID | None = None
    run: CalendarAgentRun | None = None


class CalendarLayerRead(_Schema):
    """One layer as this viewer sees it. A layer they may not read has no items."""

    key: str
    kind: Literal["view", "my_tasks", "agent_runs"]
    label: str
    available: bool = Field(
        description="False when the viewer may not read what the layer shows; it is left out."
    )
    capped: bool = False
    items: list[CalendarLayerItem] = Field(default_factory=list)


class AgendaRead(_Schema):
    """What a person has on in a range: their open tasks due in it, and the agent work
    scheduled in it. Each part is read with the person's own access."""

    tasks: CalendarLayerRead
    runs: CalendarLayerRead


class CalendarRead(_Schema):
    """A calendar view's records in one visible range, and its layers."""

    view_id: UUID
    records: list[CalendarRecord]
    capped: bool = Field(description="More records fall in the range than one read returns.")
    undated: int = Field(description="Records the view matches that have no start date.")
    layers: list[CalendarLayerRead]


class TimelineItem(_Schema):
    """One record on a timeline: a bar, a marker, or a row with no bar."""

    record: RecordRead = Field(
        description="The record as the table reads it, computed values included."
    )
    title: str
    shape: Literal["bar", "marker", "unscheduled"] = Field(
        description="`bar` has a start and an end, `marker` only an end, `unscheduled` no end."
    )


class TimelineRead(_Schema):
    """A timeline view's records over one visible range, and those it cannot draw."""

    view_id: UUID
    items: list[TimelineItem] = Field(description="Bars and markers that touch the range.")
    capped: bool = Field(description="More records touch the range than one read returns.")
    unscheduled: list[TimelineItem] = Field(
        description="Records the view matches that have no end, listed without a bar."
    )
    unscheduled_total: int = Field(description="How many records have no end, up to the count cap.")
