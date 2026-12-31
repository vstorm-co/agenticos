"""Saved views over a table's records: create, list, update, delete.

A view is a sub-resource of one table, not a shareable resource of its own - it has
no `ResourceType`, no grant subject, and "shared" means only "visible to anyone who
already has `tables:view` on the parent table" (`docs/virtual-tables.md`). Listing
and reading resolve against the table (`_load_table`); creating or reconfiguring a
view needs `tables:edit` on it, and changing or deleting one additionally requires
being its owner, or holding a `tables:edit` scope of `ALL` - not merely "can edit
the table", so a shared editor cannot silently repoint another member's saved
filter. Refused the same way every other per-resource write in this package is: a
404, never a 403 that would disclose a row exists to a caller it refuses.

Registers a `DependencyChecker` at import time: archiving a column that a saved
view the caller can both see and change still filters, sorts or groups by is
refused, naming the view, rather than leaving the view silently broken
(`dependencies.py`). Any other view never blocks the caller, since they could not
clear it out of the way; what it names of a column that is no longer live is
dropped whenever the view is read.
"""

from contextlib import suppress
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.field_errors import field_details
from app.core.permissions import Perm
from app.db.models.table_view import TableView
from app.db.models.virtual_table import VirtualTable
from app.db.updates import writable
from app.repositories import table_view_repo, virtual_table_repo
from app.schemas.table_view import (
    CalendarConfig,
    CalendarViewLayer,
    KanbanConfig,
    SprintConfig,
    TableViewConfig,
    TableViewCreate,
    TableViewList,
    TableViewRead,
    TableViewUpdate,
    TimelineConfig,
    ViewKind,
    ViewVisibility,
)
from app.schemas.virtual_table import ColumnDef, RecordFilter, RecordSort
from app.services.authz import Principal
from app.services.virtual_tables._base import Operations, _authorized
from app.services.virtual_tables.deadline import ReadDeadline, arm_if_set
from app.services.virtual_tables.dependencies import Dependent, register_dependency_checker
from app.services.virtual_tables.exceptions import InvalidQueryError
from app.services.virtual_tables.records import check_query
from app.services.virtual_tables.types import CellProblem, validate_filter


def _referenced_column_ids(config: dict[str, object]) -> set[UUID]:
    """Every column id a view's config depends on: its filters, its sort and its grouping.

    Not `visible_columns`: a view that merely shows a column loses nothing when the
    column is archived - reading the view drops the id, and it shows the rest.
    """
    ids: set[UUID] = set()
    group_by = config.get("group_by")
    if group_by:
        ids.add(UUID(str(group_by)))
    calendar = config.get("calendar")
    if isinstance(calendar, dict):
        for key in ("date_field", "end_field", "title_field", "color_by"):
            if calendar.get(key):
                ids.add(UUID(str(calendar[key])))
    kanban = config.get("kanban")
    if isinstance(kanban, dict):
        for key in ("swimlane_by", "card_sum_field"):
            if kanban.get(key):
                ids.add(UUID(str(kanban[key])))
        sprint = kanban.get("sprint")
        if isinstance(sprint, dict):
            for key in ("link_field", "assignee_field"):
                if sprint.get(key):
                    ids.add(UUID(str(sprint[key])))
    timeline = config.get("timeline")
    if isinstance(timeline, dict):
        for key in _TIMELINE_FIELDS:
            if timeline.get(key):
                ids.add(UUID(str(timeline[key])))
    filters = config.get("filters")
    for item in filters if isinstance(filters, list) else []:
        column_id = item.get("column_id") if isinstance(item, dict) else None
        if column_id:
            ids.add(UUID(str(column_id)))
    sort = config.get("sort")
    sort_by = sort.get("by") if isinstance(sort, dict) else None
    if sort_by:
        # `created_at` / `updated_at` are not column ids, so a `ValueError` here just
        # means the sort names one of those rather than a column.
        with suppress(ValueError):
            ids.add(UUID(str(sort_by)))
    return ids


async def table_view_dependents(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    column_ids: frozenset[UUID] | None,
    caller: Principal,
) -> list[Dependent]:
    """Every saved view `caller` can both see and change that depends on one of `column_ids`.

    `column_ids=None` (the whole table is being archived) does not depend on any
    view - archiving a table does not touch its views, only removing a column a
    view still uses does.

    That is the caller's own views, plus the shared ones for a caller whose
    `tables:edit` scope is `ALL`, and a task board's default view for whoever may
    change the board - the same views `_changeable_view` lets them change. Any other
    view would block them with nothing they could do about it - and another member's
    private view would name a row they may not know exists (`_visible_view` answers
    404 for it) - so it is left to drop the archived column when read (`_live_config`).
    """
    if column_ids is None:
        return []
    from app.services.task_access import manages_table

    table = await virtual_table_repo.get_table(db, table_id, organization_id=organization_id)
    default_view_id = table.default_view_id if table is not None else None
    board = await manages_table(db, caller, table_id) if default_view_id is not None else None
    views = await table_view_repo.list_visible(
        db, organization_id=organization_id, table_id=table_id, user_id=caller.subject_id
    )
    return [
        Dependent(kind="table_view", id=view.id, name=view.name)
        for view in views
        if (
            board if board is not None and view.id == default_view_id else _may_manage(caller, view)
        )
        and _referenced_column_ids(view.config) & column_ids
    ]


register_dependency_checker(table_view_dependents)


def _may_manage(ctx: Principal, view: TableView) -> bool:
    """Whether `ctx` is the one who may change or delete `view`: its owner, or a `tables:edit` `ALL` scope."""
    from app.services.authz import Action, AuthorizationService, TableViewManageTarget

    return (
        AuthorizationService()
        .decide(
            ctx,
            Action.TABLE_VIEWS_MANAGE,
            TableViewManageTarget(organization_id=view.organization_id, view=view),
        )
        .allowed
    )


def _is_name_clash(exc: IntegrityError) -> bool:
    """Whether `exc` is the view's own name-uniqueness constraint, not some other violation."""
    return getattr(exc.orig, "constraint_name", None) == "uq_table_view_owner_name"


def _live_config(view: TableView, columns: list[ColumnDef]) -> TableViewConfig:
    """Project stored clauses onto the current column types, retaining no invalid query."""
    live_columns = [column for column in columns if not column.archived]
    live = {column.id: column for column in live_columns}
    config = TableViewConfig.model_validate(view.config)
    visible = config.visible_columns
    if visible is not None:
        visible = ([item for item in visible if item in live] or None) if visible else []
    filters: list[RecordFilter] = []
    for item in config.filters:
        column = live.get(item.column_id)
        if column is None:
            continue
        try:
            validate_filter(column, item.op, item.value)
        except CellProblem:
            continue
        filters.append(item)
    sort = config.sort
    try:
        check_query(live_columns, [], sort)
    except InvalidQueryError:
        sort = RecordSort()
    grouping = live.get(config.group_by) if config.group_by is not None else None
    if grouping is not None and grouping.type != "single_select":
        grouping = None
    calendar = _live_calendar(config.calendar, live)
    timeline = _live_timeline(config.timeline, live, table_id=view.table_id)
    return TableViewConfig(
        display=config.display.model_copy(
            update={
                "column_order": [
                    key
                    for key in config.display.column_order
                    if isinstance(key, str) or key in live
                ]
            }
        ),
        filters=filters,
        search=config.search,
        sort=sort,
        visible_columns=visible,
        group_by=grouping.id if grouping is not None else None,
        calendar=calendar,
        timeline=timeline,
        kanban=_live_kanban(config.kanban, live, grouping),
    )


_SWIMLANE_TYPES = frozenset({"single_select", "user", "agent"})
_SUMMED_TYPES = frozenset({"number", "integer", "rating"})


def _kanban_problem(field: str, column: ColumnDef | None, grouping: ColumnDef | None) -> str | None:
    """Why `column` cannot be a kanban view's `field`, or None when it fits."""
    if column is None:
        return "Choose a live column"
    if field == "swimlane_by" and (
        column.type not in _SWIMLANE_TYPES or (grouping is not None and column.id == grouping.id)
    ):
        return "Choose a live single select, person or agent column other than the lanes' column"
    if field == "card_sum_field" and column.type not in _SUMMED_TYPES:
        return "Choose a live number, whole number or rating column"
    return None


def _sprint_problem(field: str, column: ColumnDef | None) -> str | None:
    """Why `column` cannot be a sprint's `link_field` or `assignee_field`, or None."""
    if column is None:
        return "Choose a live column"
    if field == "link_field" and (column.type != "link" or column.link_table_id is None):
        return "Choose a live column linking to the table of sprints"
    if field == "assignee_field" and column.type != "user":
        return "Choose a live person column"
    return None


def _lanes(grouping: ColumnDef | None) -> set[UUID]:
    if grouping is None or grouping.type != "single_select":
        return set()
    return {option.id for option in grouping.options if not option.archived}


def _live_sprint(
    sprint: SprintConfig | None, live: dict[UUID, ColumnDef], lanes: set[UUID]
) -> SprintConfig | None:
    """The sprint block while its link and a done lane remain; what else went is dropped."""
    if sprint is None or _sprint_problem("link_field", live.get(sprint.link_field)):
        return None
    done = [lane for lane in sprint.done_lanes if lane in lanes]
    if not done:
        return None
    assignee = sprint.assignee_field
    if assignee is not None and _sprint_problem("assignee_field", live.get(assignee)):
        assignee = None
    return sprint.model_copy(update={"done_lanes": done, "assignee_field": assignee})


def _live_kanban(
    kanban: KanbanConfig | None, live: dict[UUID, ColumnDef], grouping: ColumnDef | None
) -> KanbanConfig | None:
    """`kanban` with what no longer fits dropped: a column archived or retyped, a lane gone."""
    if kanban is None:
        return None
    update: dict[str, object] = {}
    for field in ("swimlane_by", "card_sum_field"):
        chosen = getattr(kanban, field)
        if chosen is not None and _kanban_problem(field, live.get(chosen), grouping):
            update[field] = None
    lanes = _lanes(grouping)
    update["column_limits"] = {
        lane: limit for lane, limit in kanban.column_limits.items() if lane in lanes
    }
    update["sprint"] = _live_sprint(kanban.sprint, live, lanes)
    return kanban.model_copy(update=update)


def check_kanban(config: TableViewConfig, columns: list[ColumnDef]) -> None:
    """Refuse a kanban block whose columns or lanes do not fit the table, naming the field.

    Raises:
        InvalidQueryError: A row or sum column that does not fit, or a limit on no lane.
    """
    kanban = config.kanban
    if kanban is None:
        return
    live = {column.id: column for column in columns if not column.archived}
    grouping = live.get(config.group_by) if config.group_by is not None else None
    for field in ("swimlane_by", "card_sum_field"):
        chosen = getattr(kanban, field)
        if chosen is None:
            continue
        problem = _kanban_problem(field, live.get(chosen), grouping)
        if problem is not None:
            raise InvalidQueryError(f"config.kanban.{field}", problem)
    lanes = _lanes(grouping)
    if any(lane not in lanes for lane in kanban.column_limits):
        raise InvalidQueryError(
            "config.kanban.column_limits", "A limit names a lane the board does not have"
        )
    sprint = kanban.sprint
    if sprint is None:
        return
    for field in ("link_field", "assignee_field"):
        chosen = getattr(sprint, field)
        if chosen is None:
            continue
        problem = _sprint_problem(field, live.get(chosen))
        if problem is not None:
            raise InvalidQueryError(f"config.kanban.sprint.{field}", problem)
    if any(lane not in lanes for lane in sprint.done_lanes):
        raise InvalidQueryError(
            "config.kanban.sprint.done_lanes", "A done lane names a lane the board does not have"
        )


def sprint_dates_problem(sprint: SprintConfig, sprint_columns: list[ColumnDef]) -> str | None:
    """Why the sprints table's start and end columns do not fit, or None when they do."""
    live = {column.id: column for column in sprint_columns if not column.archived}
    start, end = live.get(sprint.start_field), live.get(sprint.end_field)
    if start is None or end is None or start.type != "date" or end.type != "date":
        return "Choose the live date columns the sprints start and end on"
    if start.id == end.id:
        return "Choose different columns for the start and the end"
    return None


_DATE_TYPES = frozenset({"date", "datetime"})
_TIMELINE_FIELDS = (
    "start_field",
    "end_field",
    "title_field",
    "group_by",
    "status_field",
    "owner_field",
    "progress_field",
    "dependency_field",
    "line_field",
)
_OWNER_TYPES = frozenset({"user", "multi_user", "agent", "multi_agent"})
_PROGRESS_TYPES = frozenset({"number", "integer", "rollup"})


def _timeline_problem(
    field: str, column: ColumnDef | None, *, start: ColumnDef, table_id: UUID
) -> str | None:
    """Why `column` cannot be a timeline's `field`, or None when it fits."""
    if column is None:
        return "Choose a live column"
    if field == "end_field" and column.type != start.type:
        return f"Choose a live {start.type} column, as the start is"
    if field == "group_by" and column.type not in ("single_select", "link"):
        return "Choose a live single select or link column"
    if field == "status_field" and column.type != "single_select":
        return "Choose a live single select column"
    if field == "owner_field" and column.type not in _OWNER_TYPES:
        return "Choose a live person or agent column"
    if field == "progress_field" and column.type not in _PROGRESS_TYPES:
        return "Choose a live number, whole number or rollup column"
    if field == "dependency_field" and (column.type != "link" or column.link_table_id != table_id):
        return "Choose a link column to this same table"
    if field == "line_field" and column.type != "boolean":
        return "Choose a live yes/no column"
    return None


def _live_timeline(
    timeline: TimelineConfig | None, live: dict[UUID, ColumnDef], *, table_id: UUID
) -> TimelineConfig | None:
    """`timeline` with what no longer fits dropped; None without its start and end columns."""
    if timeline is None:
        return None
    start = live.get(timeline.start_field)
    if start is None or start.type not in _DATE_TYPES:
        return None
    if _timeline_problem("end_field", live.get(timeline.end_field), start=start, table_id=table_id):
        return None
    update: dict[str, UUID | None] = {}
    for field in _TIMELINE_FIELDS[2:]:
        chosen = getattr(timeline, field)
        if chosen is not None and _timeline_problem(
            field, live.get(chosen), start=start, table_id=table_id
        ):
            update[field] = None
    return timeline.model_copy(update=update)


def check_timeline(config: TableViewConfig, columns: list[ColumnDef], *, table_id: UUID) -> None:
    """Refuse a timeline view whose columns do not fit the table, naming the field that does not.

    Raises:
        InvalidQueryError: No timeline block, or one of its columns does not fit.
    """
    live = {column.id: column for column in columns if not column.archived}
    timeline = config.timeline
    if timeline is None:
        raise InvalidQueryError("config.timeline", "Choose the start and end columns")
    start = live.get(timeline.start_field)
    if start is None or start.type not in _DATE_TYPES:
        raise InvalidQueryError(
            "config.timeline.start_field", "Choose a live date or date and time column"
        )
    for field in _TIMELINE_FIELDS[1:]:
        chosen = getattr(timeline, field)
        if chosen is None:
            continue
        problem = _timeline_problem(field, live.get(chosen), start=start, table_id=table_id)
        if problem is not None:
            raise InvalidQueryError(f"config.timeline.{field}", problem)


def _live_calendar(
    calendar: CalendarConfig | None, live: dict[UUID, ColumnDef]
) -> CalendarConfig | None:
    """`calendar` with what no longer fits the live columns dropped; None without a start column.

    A start column archived or retyped leaves nothing to place records by, so the
    view asks for one again, the same way a board without its grouping column does.
    """
    if calendar is None:
        return None
    start = live.get(calendar.date_field)
    if start is None or start.type not in _DATE_TYPES:
        return None
    end = live.get(calendar.end_field) if calendar.end_field is not None else None
    colour = live.get(calendar.color_by) if calendar.color_by is not None else None
    return calendar.model_copy(
        update={
            "end_field": end.id if end is not None and end.type == start.type else None,
            "title_field": calendar.title_field if calendar.title_field in live else None,
            "color_by": colour.id
            if colour is not None and colour.type == "single_select"
            else None,
        }
    )


def check_calendar(
    config: TableViewConfig, columns: list[ColumnDef], *, view_id: UUID | None
) -> None:
    """Refuse a calendar view whose columns do not fit the table, naming the field that does not.

    The calendar block's columns must be live and of the type the calendar reads them
    as. A view layered under itself is refused; whether the viewer may read another
    view's layer is decided per viewer when the calendar is read. Filters and sort keep
    their existing treatment: unavailable clauses are dropped when the view is read.

    Raises:
        InvalidQueryError: No start column, or a calendar column that does not fit.
    """
    live = {column.id: column for column in columns if not column.archived}
    calendar = config.calendar
    if calendar is None:
        raise InvalidQueryError("config.calendar", "Choose the date column the calendar uses")
    start = live.get(calendar.date_field)
    if start is None or start.type not in _DATE_TYPES:
        raise InvalidQueryError(
            "config.calendar.date_field", "Choose a live date or date and time column"
        )
    if calendar.end_field is not None:
        end = live.get(calendar.end_field)
        if end is None or end.type != start.type:
            raise InvalidQueryError(
                "config.calendar.end_field", f"Choose a live {start.type} column, as the start is"
            )
    if calendar.title_field is not None and calendar.title_field not in live:
        raise InvalidQueryError("config.calendar.title_field", "Choose a live column")
    if calendar.color_by is not None:
        colour = live.get(calendar.color_by)
        if colour is None or colour.type != "single_select":
            raise InvalidQueryError(
                "config.calendar.color_by", "Choose a live single select column"
            )
    if view_id is not None and any(
        isinstance(layer, CalendarViewLayer) and layer.view_id == view_id
        for layer in calendar.layers
    ):
        raise InvalidQueryError("config.calendar.layers", "A calendar cannot be its own layer")


@dataclass(frozen=True)
class BoundView:
    """A saved view as a page query copies it: the view, its table's schema and its live config."""

    view: TableView
    table_id: UUID
    columns: list[ColumnDef]
    """The columns of the table's current schema version, archived ones included."""
    config: TableViewConfig
    """The view's config with unavailable or type-incompatible clauses dropped."""
    filters_dropped: bool
    """Whether a stored filter was dropped, so the view now matches more records."""


def _view_not_found(view_id: UUID) -> NotFoundError:
    return NotFoundError(message="View not found", details={"view_id": view_id})


def _read(
    view: TableView, *, columns: list[ColumnDef], can_manage: bool, can_delete: bool
) -> TableViewRead:
    return TableViewRead(
        id=view.id,
        table_id=view.table_id,
        owner_user_id=view.owner_user_id,
        name=view.name,
        kind=cast(ViewKind, view.kind),
        visibility=cast(ViewVisibility, view.visibility),
        config=_live_config(view, columns),
        can_manage=can_manage,
        can_delete=can_delete,
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


class TableViewOperations(Operations):
    """List, create, read, update and delete the saved views of one table."""

    async def list_views(
        self,
        ctx: Principal,
        table_id: UUID,
        *,
        kind: ViewKind | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> TableViewList:
        """The caller's own views plus the shared ones, under this table: one page, own first."""
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        live = await self._live_columns(table)
        edits = await self._edits_table(ctx, table)
        board = await self._board_manager(ctx, table)
        views = await table_view_repo.list_visible(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table_id,
            user_id=ctx.subject_id,
            kind=kind,
            skip=skip,
            limit=limit,
        )
        total = await table_view_repo.count_visible(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table_id,
            user_id=ctx.subject_id,
            kind=kind,
        )
        return TableViewList(
            items=[
                self._to_read(
                    ctx,
                    view,
                    live,
                    edits_table=edits,
                    board_default=board if view.id == table.default_view_id else None,
                )
                for view in views
            ],
            total=total,
        )

    async def create_view(
        self, ctx: Principal, table_id: UUID, data: TableViewCreate
    ) -> TableViewRead:
        """Save a view. Creating one is a table-edit action, not a per-view one."""
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, lock=True)
        if data.kind == "calendar":
            check_calendar(data.config, await self._columns(table), view_id=None)
        elif data.kind == "timeline":
            check_timeline(data.config, await self._columns(table), table_id=table_id)
        elif data.kind == "kanban":
            columns = await self._columns(table)
            check_kanban(data.config, columns)
            await self._check_sprint(ctx, data.config, columns)
        if await table_view_repo.get_by_name(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table_id,
            owner_user_id=ctx.subject_id,
            name=data.name,
        ):
            raise AlreadyExistsError(
                message=f"A view named '{data.name}' already exists.", details={"name": data.name}
            )
        try:
            view = await table_view_repo.create(
                self.db,
                organization_id=ctx.organization_id,
                table_id=table_id,
                owner_user_id=ctx.subject_id,
                name=data.name,
                kind=data.kind,
                visibility=data.visibility,
                config=data.config.model_dump(mode="json"),
            )
        except IntegrityError as exc:
            # The name check above is not atomic: two concurrent saves of the
            # same name both pass it, and `UniqueConstraint(table_id,
            # owner_user_id, name)` refuses the second insert. Translate that
            # into the same 409 the check raises, rather than an unhandled 500 -
            # but only when it is genuinely that constraint that fired; anything
            # else (the table itself vanishing concurrently, say) is a bug worth
            # its own 500, not a name collision this caller never asked about.
            if not _is_name_clash(exc):
                raise
            raise AlreadyExistsError(
                message=f"A view named '{data.name}' already exists.", details={"name": data.name}
            ) from exc
        return self._to_read(ctx, view, await self._live_columns(table), edits_table=True)

    async def get_view(self, ctx: Principal, table_id: UUID, view_id: UUID) -> TableViewRead:
        """One view, if the caller may see the table and either owns it or it is shared."""
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        view = await self._visible_view(ctx, table_id, view_id)
        return self._to_read(
            ctx,
            view,
            await self._live_columns(table),
            edits_table=await self._edits_table(ctx, table),
            board_default=(
                await self._board_manager(ctx, table) if view.id == table.default_view_id else None
            ),
        )

    async def update_view(
        self, ctx: Principal, table_id: UUID, view_id: UUID, data: TableViewUpdate
    ) -> TableViewRead:
        """Rename, reconfigure or reshare a view.

        Needs `tables:edit` on the table, the same as creating one: an owner whose
        edit access was taken away may no longer publish or repoint a view. Refused
        to anyone but its owner or a caller whose `tables:edit` scope is `ALL`, and a
        private view only ever to its owner: an `ALL`-scope caller may delete another
        member's private view but never change it or read it back. Every such
        refusal is a 404, the same as every other per-resource write in this
        package: whether a row may be changed is not disclosed to a caller it refuses.

        Sharing a view or making it private is its owner's choice alone, so a
        visibility change from anyone else is refused outright. A task board's default
        view is part of the board, so only someone who may change the board changes it,
        whoever saved it.

        Raises:
            NotFoundError: The view is not this caller's to change.
            AuthorizationError: Someone other than the owner changes its visibility, or
                the view is a task board's default and this caller may not change the board.
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, lock=True)
        view, board_default = await self._changeable_view(ctx, table, view_id)
        if not self._visible_to(ctx, view):
            raise _view_not_found(view_id)
        if (
            data.visibility is not None
            and data.visibility != view.visibility
            and view.owner_user_id != ctx.subject_id
        ):
            message = "Only the person who saved this view can share it or make it private"
            raise AuthorizationError(message=message, details=field_details("visibility", message))
        # `config` excluded from `writable`: its column is JSONB, not a scalar, so it needs
        # `model_dump(mode="json")` on the nested model to keep a `UUID` from reaching asyncpg
        # unserialized, and `writable` does not offer a per-field dump mode.
        if data.visibility == "private" and table.default_view_id == view.id:
            raise BadRequestError(
                message="Choose another default view before making this view private"
            )
        changes = writable(data, over=TableView, exclude={"config"})
        new_name = changes.get("name")
        if (
            new_name is not None
            and new_name != view.name
            and await table_view_repo.get_by_name(
                self.db,
                organization_id=ctx.organization_id,
                table_id=table_id,
                owner_user_id=view.owner_user_id,
                name=new_name,
            )
        ):
            raise AlreadyExistsError(
                message=f"A view named '{new_name}' already exists.",
                details={"name": new_name},
            )
        if data.config is not None:
            if view.kind == "calendar":
                check_calendar(data.config, await self._columns(table), view_id=view.id)
            elif view.kind == "timeline":
                check_timeline(data.config, await self._columns(table), table_id=view.table_id)
            elif view.kind == "kanban":
                columns = await self._columns(table)
                check_kanban(data.config, columns)
                await self._check_sprint(ctx, data.config, columns)
            changes["config"] = data.config.model_dump(mode="json")
        if changes:
            try:
                view = await table_view_repo.update(self.db, view=view, update_data=changes)
            except IntegrityError as exc:
                # Only a concurrent rename to the same name can violate the
                # name constraint here - the name check above is not atomic, so
                # two concurrent renames both pass it, and the loser's write
                # hits `UniqueConstraint(table_id, owner_user_id, name)`.
                # Anything else - no rename in this update, or a different
                # constraint entirely (the owner row vanishing concurrently,
                # say) - is a bug worth its own 500, not a name collision this
                # caller asked to change into.
                if new_name is None or not _is_name_clash(exc):
                    raise
                raise AlreadyExistsError(
                    message=f"A view named '{new_name}' already exists.",
                    details={"name": new_name},
                ) from exc
        return self._to_read(
            ctx,
            view,
            await self._live_columns(table),
            edits_table=True,
            board_default=board_default,
        )

    async def delete_view(self, ctx: Principal, table_id: UUID, view_id: UUID) -> None:
        """Delete a view. Refused (404) to anyone but its owner or a caller with `tables:edit` `ALL`.

        Needs only `tables:view` on the table, unlike changing one: an owner who lost
        edit access can still clear away their own views. A task board's default view
        is deleted only by someone who may change the board (403).
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        view, _board_default = await self._changeable_view(ctx, table, view_id)
        await table_view_repo.delete(self.db, view=view)

    async def find_view(
        self, ctx: Principal, view_id: UUID, *, deadline: ReadDeadline | None = None
    ) -> BoundView:
        """A view by id alone, if `ctx` may see its table and either owns it or it is shared.

        What a page binding names a view by: the table is the view's own, not the
        caller's to give. A missing view, another organization's, someone
        else's private one and one on a table `ctx` may not reach all raise the same
        `NotFoundError("View not found")`, naming only the view id, so no refusal says
        a view or its table exists. Visibility is checked before archiving, so someone
        else's private view on an archived table is not found rather than archived.
        With a `deadline`, each of its statements is armed with it first.

        Raises:
            NotFoundError: The view is not one `ctx` may see.
            TableArchivedError: The view is visible to `ctx`, and its table is archived.
            DeadlineReached: Too little of `deadline` is left for the next statement.
        """
        await arm_if_set(self.db, deadline)
        view = await table_view_repo.get(
            self.db, organization_id=ctx.organization_id, view_id=view_id
        )
        if view is None:
            raise _view_not_found(view_id)
        try:
            table = await self._load_table(ctx, view.table_id, Perm.TABLES_VIEW, deadline=deadline)
        except NotFoundError:
            # `from None`: the table's own 404 names the table, and chained it would
            # travel with the view's wherever the error is logged or inspected.
            raise _view_not_found(view_id) from None
        if not self._visible_to(ctx, view):
            raise _view_not_found(view_id)
        self._ensure_live(table)
        return await self._bound(view, table, deadline=deadline)

    async def _bound(
        self, view: TableView, table: VirtualTable, *, deadline: ReadDeadline | None = None
    ) -> BoundView:
        columns = await self._columns(table, deadline=deadline)
        config = _live_config(view, columns)
        stored = TableViewConfig.model_validate(view.config)
        return BoundView(
            view=view,
            table_id=table.id,
            columns=columns,
            config=config,
            filters_dropped=len(stored.filters) > len(config.filters),
        )

    async def _check_sprint(
        self, ctx: Principal, config: TableViewConfig, columns: list[ColumnDef]
    ) -> None:
        """Refuse a sprint block whose dates are not the sprints table's own date columns.

        The sprints table is read as the caller: one they cannot see is refused like a
        column that does not fit, without saying what it holds.
        """
        sprint = config.kanban.sprint if config.kanban is not None else None
        if sprint is None:
            return
        linked = next(
            (column.link_table_id for column in columns if column.id == sprint.link_field), None
        )
        if linked is None:
            raise InvalidQueryError(
                "config.kanban.sprint.link_field", "Choose a column linking to the sprints"
            )
        try:
            sprints = await self._load_table(ctx, linked, Perm.TABLES_VIEW)
        except NotFoundError:
            raise InvalidQueryError(
                "config.kanban.sprint.link_field", "You cannot see the table this column links to"
            ) from None
        problem = sprint_dates_problem(sprint, await self._columns(sprints))
        if problem is not None:
            raise InvalidQueryError("config.kanban.sprint.start_field", problem)

    async def _visible_view(self, ctx: Principal, table_id: UUID, view_id: UUID) -> TableView:
        view = await table_view_repo.get(
            self.db, organization_id=ctx.organization_id, view_id=view_id
        )
        # A private view owned by someone else is not merely refused, it does not exist for this
        # caller: whether it exists is itself something only its owner or a shared view discloses.
        if view is None or view.table_id != table_id or not self._visible_to(ctx, view):
            raise _view_not_found(view_id)
        return view

    async def _changeable_view(
        self, ctx: Principal, table: VirtualTable, view_id: UUID
    ) -> tuple[TableView, bool | None]:
        """The view `ctx` may change or delete, and whether it is a task board's default.

        A board's default view belongs to the board rather than to whoever saved it:
        someone who may change the board - its group's lead or project's owner as much
        as an administrator - changes it, and nobody else does, not even its owner.
        Every other view is `_manageable_view`'s.

        Raises:
            NotFoundError: The view is not this caller's to change.
            AuthorizationError: A board's default view, and `ctx` may not change the board.
        """
        board = await self._board_manager(ctx, table) if view_id == table.default_view_id else None
        if board is None:
            return await self._manageable_view(ctx, table.id, view_id), None
        # A default view is always shared, so anyone who reaches the board sees it: a
        # caller who may not change the board is told so rather than told it is missing.
        view = await self._visible_view(ctx, table.id, view_id)
        if not board:
            await self._ensure_manages_board(ctx, table)
        return view, board

    async def _manageable_view(self, ctx: Principal, table_id: UUID, view_id: UUID) -> TableView:
        """A view the caller may change or delete - its owner, or a `tables:edit` `ALL` scope.

        A view the caller may only *see* (shared, someone else's) answers the same 404 a
        private view does: every other per-resource write in this package refuses by hiding
        the row rather than by naming why, and a view is no exception.

        Deliberately does not route through `_visible_view`: whether a caller may manage a
        view is exactly `_may_manage`, and gating on visibility first would hide a private
        view from an `ALL`-scope caller `_may_manage` already says may manage it - "visible
        but not manageable" (a shared view, wrong owner, no `ALL` scope) still 404s, since
        `_may_manage` alone decides that case too. Without this, a member's private view
        survives them leaving the organization, with no one left able to reach - and so
        delete - it.
        """
        view = await table_view_repo.get(
            self.db, organization_id=ctx.organization_id, view_id=view_id
        )
        if view is None or view.table_id != table_id or not _may_manage(ctx, view):
            raise _view_not_found(view_id)
        return view

    @staticmethod
    def _visible_to(ctx: Principal, view: TableView) -> bool:
        return view.visibility == "shared" or view.owner_user_id == ctx.subject_id

    async def _live_columns(self, table: VirtualTable) -> list[ColumnDef]:
        return [column for column in await self._columns(table) if not column.archived]

    async def _edits_table(self, ctx: Principal, table: VirtualTable) -> bool:
        """Whether the caller holds `tables:edit` on the table - what changing a view needs."""
        return await _authorized(self.db, ctx, table, Perm.TABLES_EDIT)

    @staticmethod
    def _to_read(
        ctx: Principal,
        view: TableView,
        live: list[ColumnDef],
        *,
        edits_table: bool,
        board_default: bool | None = None,
    ) -> TableViewRead:
        """`board_default` is, for a task board's default view, whether `ctx` may change the
        board - which decides it in place of who saved the view; None for any other view."""
        may_manage = _may_manage(ctx, view) if board_default is None else board_default
        return _read(
            view, columns=live, can_manage=may_manage and edits_table, can_delete=may_manage
        )
