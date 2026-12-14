"""Tables started from a template: the columns and the views, made in one step (#3900).

A template is code, not data: its columns, and the views it saves once the new
table's columns have their ids, found by the labels the template gave them. It is
applied through the same table and view services a person creating them by hand
goes through, as that person, so every check, audit entry and quota still
applies. A template whose view kind the deployment does not ship is simply not
listed.

A template may make a companion table first, as the sprint template makes its
table of sprints: the template's one link column then links to it, and its views
may name the companion's columns too. The companion takes the new table's name
with a suffix, numbered when a live table already holds it.

The task board is not here: a person has one, and the console opens it
(`POST /tasks/boards`) rather than making a second.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.repositories import virtual_table_repo
from app.schemas.table_view import (
    CalendarConfig,
    KanbanConfig,
    SprintConfig,
    TableViewConfig,
    TableViewCreate,
    TimelineConfig,
    ViewKind,
)
from app.schemas.virtual_table import (
    MAX_LABEL,
    ColumnInput,
    ColumnTypeName,
    OptionColor,
    OptionInput,
    RecordFilter,
    RecordSort,
    TableCreate,
    TableRead,
    TableTemplateColumn,
    TableTemplateCompanion,
    TableTemplateId,
    TableTemplateList,
    TableTemplateRead,
    TableUpdate,
)
from app.services.virtual_tables.facade import TableViewService, VirtualTableService


def _column(
    label: str, type_: ColumnTypeName, options: tuple[tuple[str, OptionColor], ...] = ()
) -> ColumnInput:
    return ColumnInput(
        label=label,
        type=type_,
        options=[OptionInput(label=name, color=color) for name, color in options],
    )


def _view(name: str, kind: ViewKind, **config: object) -> TableViewCreate:
    return TableViewCreate(
        name=name, kind=kind, visibility="shared", config=TableViewConfig.model_validate(config)
    )


type _Views = Callable[[Mapping[str, UUID]], list[TableViewCreate]]
"""The views to save, from the new ids by label: a column's as `Label`, an option's as
`Label/Option`, a companion's column's by its own label."""


@dataclass(frozen=True)
class _Companion:
    name_suffix: str
    columns: list[ColumnInput]
    views: _Views
    view_kinds: tuple[ViewKind, ...]


@dataclass(frozen=True)
class _Template:
    columns: list[ColumnInput]
    #: The shared views to save, from the new columns' ids by label; the first is the default.
    views: _Views
    #: Their kinds in the same order, for the template list.
    view_kinds: tuple[ViewKind, ...]
    #: A table made first, which this template's one link column links to.
    companion: _Companion | None = None


_NUMBER_ROOM = 4
"""Room kept in a companion's name for " 999", should that many be taken."""


def _named(name: str, suffix: str) -> str:
    return f"{name[: MAX_LABEL - _NUMBER_ROOM - len(suffix) - 1].rstrip()} {suffix}"


def _ids(table: TableRead) -> dict[str, UUID]:
    ids = {column.label: column.id for column in table.columns}
    for column in table.columns:
        ids.update({f"{column.label}/{option.label}": option.id for option in column.options})
    return ids


_NOTE = _Template(
    columns=[
        _column("Title", "text"),
        _column(
            "Tags", "multi_select", (("Idea", "purple"), ("Reference", "blue"), ("Draft", "gray"))
        ),
        _column("Page", "rich_text"),
    ],
    views=lambda ids: [_view("Notes", "list", sort=RecordSort(by="updated_at", direction="desc"))],
    view_kinds=("list",),
)

_CALENDAR = _Template(
    columns=[
        _column("Title", "text"),
        _column("Starts", "datetime"),
        _column("Ends", "datetime"),
        _column(
            "Kind", "single_select", (("Meeting", "blue"), ("Deadline", "red"), ("Event", "green"))
        ),
        _column("Notes", "long_text"),
    ],
    views=lambda ids: [
        _view(
            "Calendar",
            "calendar",
            calendar=CalendarConfig(
                date_field=ids["Starts"],
                end_field=ids["Ends"],
                title_field=ids["Title"],
                color_by=ids["Kind"],
            ),
        ),
        _view("All events", "table", sort=RecordSort(by=str(ids["Starts"]))),
    ],
    view_kinds=("calendar", "table"),
)

_ROADMAP = _Template(
    columns=[
        _column("Item", "text"),
        _column("Start", "date"),
        _column("End", "date"),
        _column(
            "Status",
            "single_select",
            # Yellow is what a timeline draws as at risk.
            (
                ("Planned", "gray"),
                ("In progress", "blue"),
                ("At risk", "yellow"),
                ("Done", "green"),
            ),
        ),
        _column("Owner", "user"),
        _column("Progress", "integer"),
        _column(
            "Area",
            "single_select",
            (("Product", "purple"), ("Engineering", "blue"), ("Growth", "green")),
        ),
    ],
    views=lambda ids: [
        _view(
            "Roadmap",
            "timeline",
            timeline=TimelineConfig(
                start_field=ids["Start"],
                end_field=ids["End"],
                title_field=ids["Item"],
                group_by=ids["Area"],
                status_field=ids["Status"],
                owner_field=ids["Owner"],
                progress_field=ids["Progress"],
            ),
        ),
        _view("By status", "kanban", group_by=ids["Status"]),
    ],
    view_kinds=("timeline", "kanban"),
)

_CRM = _Template(
    columns=[
        _column("Company", "text"),
        _column(
            "Stage",
            "single_select",
            (
                ("Lead", "gray"),
                ("Qualified", "blue"),
                ("Proposal", "purple"),
                ("Won", "green"),
                ("Lost", "red"),
            ),
        ),
        _column("Value", "number"),
        _column("Owner", "user"),
        _column("Contact", "email"),
        _column("Next step", "date"),
        _column("Notes", "long_text"),
    ],
    views=lambda ids: [
        _view("Pipeline", "kanban", group_by=ids["Stage"]),
        _view("All deals", "table"),
    ],
    view_kinds=("kanban", "table"),
)

_MEETING_NOTES = _Template(
    columns=[
        _column("Title", "text"),
        _column("Date", "datetime"),
        _column(
            "Type", "single_select", (("1:1", "purple"), ("Team", "blue"), ("Customer", "green"))
        ),
        _column("Attendees", "multi_user"),
        _column("Notes", "rich_text"),
    ],
    views=lambda ids: [
        _view("Meetings", "list", sort=RecordSort(by=str(ids["Date"]), direction="desc")),
        _view(
            "Calendar",
            "calendar",
            calendar=CalendarConfig(
                date_field=ids["Date"], title_field=ids["Title"], color_by=ids["Type"]
            ),
        ),
    ],
    view_kinds=("list", "calendar"),
)

_SPRINTS = _Companion(
    name_suffix="sprints",
    columns=[
        _column("Name", "text"),
        _column("Sprint start", "date"),
        _column("Sprint end", "date"),
        _column("Goal", "long_text"),
    ],
    views=lambda ids: [
        _view("Sprints", "table", sort=RecordSort(by=str(ids["Sprint start"]), direction="desc"))
    ],
    view_kinds=("table",),
)


def _sprint_views(ids: Mapping[str, UUID]) -> list[TableViewCreate]:
    sprint = SprintConfig(
        link_field=ids["Sprint"],
        start_field=ids["Sprint start"],
        end_field=ids["Sprint end"],
        done_lanes=[ids["Status/Done"]],
        assignee_field=ids["Assignee"],
    )
    return [
        _view(
            "Sprint board",
            "kanban",
            group_by=ids["Status"],
            kanban=KanbanConfig(card_sum_field=ids["Points"], sprint=sprint),
            sort=RecordSort(by=str(ids["Rank"])),
        ),
        _view(
            "Backlog",
            "table",
            filters=[RecordFilter(column_id=ids["Sprint"], op="is_null", value=True)],
            sort=RecordSort(by=str(ids["Rank"])),
        ),
        _view(
            "By person",
            "kanban",
            group_by=ids["Status"],
            kanban=KanbanConfig(swimlane_by=ids["Assignee"], card_sum_field=ids["Points"]),
        ),
        _view(
            "Timeline",
            "timeline",
            timeline=TimelineConfig(
                start_field=ids["Start"],
                end_field=ids["Due"],
                title_field=ids["Title"],
                group_by=ids["Epic"],
                status_field=ids["Status"],
                owner_field=ids["Assignee"],
            ),
        ),
        _view("All work", "table", sort=RecordSort(by=str(ids["Key"]))),
    ]


_SPRINT = _Template(
    columns=[
        ColumnInput(label="Key", type="autonumber", prefix="TASK"),
        _column("Title", "text"),
        _column(
            "Type",
            "single_select",
            (("Story", "blue"), ("Bug", "red"), ("Task", "gray"), ("Spike", "purple")),
        ),
        _column(
            "Status",
            "single_select",
            (
                ("Backlog", "gray"),
                ("To do", "blue"),
                ("In progress", "yellow"),
                ("In review", "purple"),
                ("Done", "green"),
            ),
        ),
        _column("Points", "integer"),
        _column("Epic", "single_select", (("Epic one", "purple"), ("Epic two", "blue"))),
        _column("Assignee", "user"),
        _column("Agent", "agent"),
        _column("Sprint", "link"),
        _column("Rank", "number"),
        _column("Start", "date"),
        _column("Due", "date"),
        _column("Details", "rich_text"),
    ],
    views=_sprint_views,
    view_kinds=("kanban", "table", "kanban", "timeline", "table"),
    companion=_SPRINTS,
)

_TEMPLATES: dict[TableTemplateId, _Template] = {
    "note": _NOTE,
    "calendar": _CALENDAR,
    "roadmap": _ROADMAP,
    "crm": _CRM,
    "meeting_notes": _MEETING_NOTES,
    "sprint": _SPRINT,
}


def list_templates() -> TableTemplateList:
    """What each template makes: its columns and the kinds of its views, default first."""
    return TableTemplateList(
        items=[
            TableTemplateRead(
                id=template_id,
                columns=[
                    TableTemplateColumn(label=column.label, type=column.type)
                    for column in template.columns
                ],
                view_kinds=list(template.view_kinds),
                companion=(
                    TableTemplateCompanion(
                        name_suffix=template.companion.name_suffix,
                        columns=[
                            TableTemplateColumn(label=column.label, type=column.type)
                            for column in template.companion.columns
                        ],
                        view_kinds=list(template.companion.view_kinds),
                    )
                    if template.companion is not None
                    else None
                ),
            )
            for template_id, template in _TEMPLATES.items()
        ]
    )


class TableTemplateService:
    """Create a table from a template, as the caller, through the table and view services."""

    def __init__(self, db: AsyncSession) -> None:
        self.tables = VirtualTableService(db)
        self.views = TableViewService(db)

    async def create(
        self, ctx: AuthContext, template: TableTemplateId, data: TableCreate
    ) -> TableRead:
        """The table, its columns and its shared views, with the first view as its default.

        A template with a companion makes that table first, shared as this one is, and
        links this one's link column to it. All in the request's transaction: a
        refused view leaves no half-made table.
        """
        chosen = _TEMPLATES[template]
        columns, ids = chosen.columns, dict[str, UUID]()
        if chosen.companion is not None:
            companion = await self._make(
                ctx,
                data.model_copy(
                    update={
                        "name": await self._free_name(
                            ctx,
                            data.companion_name or _named(data.name, chosen.companion.name_suffix),
                        ),
                        "description": None,
                        "companion_name": None,
                    }
                ),
                chosen.companion.columns,
                chosen.companion.views,
                {},
            )
            ids = _ids(companion)
            columns = [
                column.model_copy(update={"link_table_id": companion.id})
                if column.type == "link"
                else column
                for column in columns
            ]
        table = await self._make(
            ctx, data.model_copy(update={"companion_name": None}), columns, chosen.views, ids
        )
        return await self.tables.describe_table(ctx, table.id)

    async def _make(
        self,
        ctx: AuthContext,
        data: TableCreate,
        columns: list[ColumnInput],
        views: _Views,
        known: Mapping[str, UUID],
    ) -> TableRead:
        table = await self.tables.create_table(
            ctx, data.model_copy(update={"columns": columns, "template": None})
        )
        ids = {**known, **_ids(table)}
        saved = [await self.views.create_view(ctx, table.id, view) for view in views(ids)]
        await self.tables.update_table(ctx, table.id, TableUpdate(default_view_id=saved[0].id))
        return table

    async def _free_name(self, ctx: AuthContext, base: str) -> str:
        """`base`, numbered from 2 while a live table holds it, within the label limit."""
        base = base[: MAX_LABEL - _NUMBER_ROOM].rstrip()
        candidate, number = base, 1
        while await virtual_table_repo.get_live_table_by_name(
            self.tables.db, candidate, organization_id=ctx.organization_id
        ):
            number += 1
            candidate = f"{base} {number}"
        return candidate
