"""Tables started from a template: the columns and the views, made in one step (#3900).

A template is code, not data: its columns, and the views it saves once the new
table's columns have their ids, found by the labels the template gave them. It is
applied through the same table and view services a person creating them by hand
goes through, as that person, so every check, audit entry and quota still
applies. A template whose view kind the deployment does not ship is simply not
listed.

The task board is not here: a person has one, and the console opens it
(`POST /tasks/boards`) rather than making a second.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.schemas.table_view import (
    CalendarConfig,
    TableViewConfig,
    TableViewCreate,
    TimelineConfig,
    ViewKind,
)
from app.schemas.virtual_table import (
    ColumnInput,
    ColumnTypeName,
    OptionColor,
    OptionInput,
    RecordSort,
    TableCreate,
    TableRead,
    TableTemplateColumn,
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


@dataclass(frozen=True)
class _Template:
    columns: list[ColumnInput]
    #: The shared views to save, from the new columns' ids by label; the first is the default.
    views: _Views
    #: Their kinds in the same order, for the template list.
    view_kinds: tuple[ViewKind, ...]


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

_TEMPLATES: dict[TableTemplateId, _Template] = {
    "note": _NOTE,
    "calendar": _CALENDAR,
    "roadmap": _ROADMAP,
    "crm": _CRM,
    "meeting_notes": _MEETING_NOTES,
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

        All in the request's transaction: a refused view leaves no half-made table.
        """
        chosen = _TEMPLATES[template]
        table = await self.tables.create_table(
            ctx, data.model_copy(update={"columns": chosen.columns, "template": None})
        )
        ids = {column.label: column.id for column in table.columns}
        saved = [await self.views.create_view(ctx, table.id, view) for view in chosen.views(ids)]
        await self.tables.update_table(ctx, table.id, TableUpdate(default_view_id=saved[0].id))
        return await self.tables.describe_table(ctx, table.id)
