"""A calendar view's records in one visible range, and the layers drawn under them.

A calendar never loads a whole table: it reads the records whose start, or whose
span, falls in the range the person is looking at, up to `MAX_CALENDAR_RECORDS`,
and says when there were more. A span is two conjunctive queries, since a query's
filters all have to hold: the records that start inside the range, and those that
start before it and end inside or after its start.

Every layer is read as the viewer, with the access they have, never as the view's
owner: a shared calendar shows each person only what they may read. A layer they
may not read comes back `available: false` with no items and no name, so the chip
can say something is hidden without saying what.
"""

import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from app.core.exceptions import NotFoundError
from app.core.permissions import Perm
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.task_board import TaskBoard, TaskLink
from app.repositories import agent_run_repo, agent_trigger_repo, group_repo, virtual_table_repo
from app.repositories import task as task_repo
from app.repositories.virtual_table import FilterClause, SearchClause, SortClause
from app.schemas.table_view import (
    AgendaRead,
    CalendarAgentRun,
    CalendarConfig,
    CalendarLayer,
    CalendarLayerItem,
    CalendarLayerRead,
    CalendarRead,
    CalendarRecord,
    CalendarRunsLayer,
    CalendarTasksLayer,
    TableViewConfig,
)
from app.schemas.virtual_table import (
    MAX_COUNT,
    MAX_FILTERS,
    ColumnDef,
    OptionColor,
    RecordFilter,
    RecordRead,
)
from app.services.access import AGENT
from app.services.authz import Action, AuthorizationService, PrincipalService
from app.services.authz.list_reach import action_and_target
from app.services.authz.types import Principal
from app.services.virtual_tables.computed import read_through
from app.services.virtual_tables.exceptions import InvalidQueryError, TableArchivedError
from app.services.virtual_tables.records import _filters, _search
from app.services.virtual_tables.table_views import TableViewOperations, _live_config
from app.services.virtual_tables.types import COLUMN_TYPES, SqlKind

MAX_CALENDAR_RECORDS = 500
"""The most records one calendar read returns; more sets `capped`."""
MAX_LAYER_ITEMS = 300
"""The most entries one layer returns."""
MAX_CALENDAR_SPAN = timedelta(days=62)
"""The widest range one read covers: a month grid with its leading and trailing weeks."""
MAX_AGENDA_SPAN = timedelta(days=7)
"""The widest range one agenda read covers: a day, or a working week."""
MAX_TASK_BOARDS = 20
"""The task boards a *My tasks* layer reads, the person's own first."""
MAX_TASK_ROWS = 2000
"""The due rows a *My tasks* layer looks through on one board for the viewer's open tasks."""
MAX_ROUTINES = 200
"""The routines an *Agent runs* layer expands into fires."""
MAX_FIRES_PER_ROUTINE = 62
"""A routine firing every minute would otherwise fill the layer on its own."""
_PAGE = 100
_RECENT_RUNS = 5


_WORKING_FILTERS = TypeAdapter(Annotated[list[RecordFilter], Field(max_length=MAX_FILTERS)])


def working(config: TableViewConfig, filters: str | None, search: str | None) -> TableViewConfig:
    """`config` narrowed by what is on screen: unsaved filters or search replace the saved.

    `filters` is the JSON list a read's query parameter carries. An empty `search`
    is no search, as an emptied search box is.

    Raises:
        InvalidQueryError: `filters` is not a JSON list of record filters.
    """
    update: dict[str, object] = {}
    if filters is not None:
        try:
            update["filters"] = _WORKING_FILTERS.validate_json(filters)
        except PydanticValidationError as problem:
            raise InvalidQueryError(
                "filters", f"Not a list of record filters: {problem.errors()[0]['msg']}"
            ) from None
    if search is not None:
        update["search"] = search or None
    return config.model_copy(update=update)


@dataclass(frozen=True)
class _Range:
    """The visible range as each column type compares it: dates inclusive, instants half-open."""

    start: datetime
    end: datetime

    def bounds(self, kind: SqlKind) -> tuple[str, str, Literal["lt", "lte"]]:
        """The low bound, the high bound and the operator that closes the high end."""
        if kind is SqlKind.DATE:
            last = self.end - timedelta(microseconds=1)
            return self.start.date().isoformat(), last.date().isoformat(), "lte"
        return _instant(self.start), _instant(self.end), "lt"


def _instant(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


_CLOCK_CHANGE = timedelta(hours=1)
"""The most a zone's clock moves at once, which a span in local days may carry."""


def _check_range(
    start: datetime,
    end: datetime,
    *,
    longest: timedelta = MAX_CALENDAR_SPAN,
    too_long: str = "",
    local_days: bool = False,
) -> _Range:
    """`[start, end)` as a range, refused when naive, reversed or longer than `longest`.

    With `local_days`, `longest` is counted on the clocks the two ends name, so a
    week of a person's days that crosses a clock change - 169 hours when the clocks
    go back - is still a week (#3959 review); never more than an hour past it.
    """
    if start.tzinfo is None or end.tzinfo is None:
        raise InvalidQueryError("start", "Send the range with a time zone offset")
    if end <= start:
        raise InvalidQueryError("end", "The end must come after the start")
    span = end - start
    if local_days:
        on_the_clock = end.replace(tzinfo=None) - start.replace(tzinfo=None)
        too_wide = on_the_clock > longest or span > longest + _CLOCK_CHANGE
    else:
        too_wide = span > longest
    if too_wide:
        raise InvalidQueryError("end", too_long or "A calendar reads at most 62 days at a time")
    return _Range(start=start, end=end)


def _title(record: RecordRead, columns: Sequence[ColumnDef], title_field: UUID | None) -> str:
    """What a record is called on the calendar: its title column, else its first text."""
    by_id = {column.id: column for column in columns}
    candidates = (
        [by_id[title_field]]
        if title_field is not None and title_field in by_id
        else [column for column in columns if not column.archived and column.type == "text"]
    )
    for column in candidates:
        key = str(column.id)
        if column.type == "link":
            labels = [linked.label for linked in record.links.get(key, [])]
            if labels:
                return ", ".join(labels)
            continue
        value = record.values.get(key)
        if value is None or value == "":
            continue
        options = {str(option.id): option.label for option in column.options}
        if isinstance(value, list):
            return ", ".join(options.get(str(item), str(item)) for item in value)
        return options.get(str(value), str(value))
    return ""


# The tints an option without a colour of its own takes by its place in its
# column, as the console's option chips do, so a calendar coloured by a
# column whose options nobody coloured still tells them apart.
_OPTION_TONES: tuple[OptionColor, ...] = ("blue", "green", "yellow", "purple", "red", "gray")


def _colour(record: RecordRead, columns: Sequence[ColumnDef], color_by: UUID | None) -> str | None:
    if color_by is None:
        return None
    column = next((item for item in columns if item.id == color_by), None)
    value = record.values.get(str(color_by))
    if column is None or value is None:
        return None
    for index, option in enumerate(column.options):
        if str(option.id) == str(value):
            return option.color or _OPTION_TONES[index % len(_OPTION_TONES)]
    return None


class CalendarOperations(TableViewOperations):
    """Reading a calendar view over a range, with its layers."""

    async def read_agenda(self, ctx: Principal, *, start: datetime, end: datetime) -> AgendaRead:
        """The caller's open tasks due in `[start, end)` and the agent work scheduled in it.

        The same two readings a calendar view's *My tasks* and *Agent runs* layers make,
        without a table: what an agent reads to plan a person's day.

        Raises:
            InvalidQueryError: The range is malformed or wider than 7 days, counted
                on the clocks its two ends name.
        """
        window = _check_range(
            start,
            end,
            longest=MAX_AGENDA_SPAN,
            too_long="An agenda reads at most 7 days at a time",
            local_days=True,
        )
        tasks = await self._tasks_layer(ctx, window)
        runs = await self._runs_layer(ctx, window)
        return AgendaRead(tasks=tasks, runs=runs, not_covered=agenda_gaps(tasks, runs))

    async def read_calendar(
        self,
        ctx: Principal,
        table_id: UUID,
        view_id: UUID,
        *,
        start: datetime,
        end: datetime,
        filters: str | None = None,
        search: str | None = None,
    ) -> CalendarRead:
        """The view's records whose start or span falls in `[start, end)`, and its layers.

        The view's filters and search narrow the records, as they do in every other
        kind; `filters` (JSON) or `search`, given, replace the saved ones (`working`).
        `undated` counts the records those filters match that have no start, so the
        view can say how many it does not show.

        Raises:
            NotFoundError: The table or view is not one `ctx` may see.
            InvalidQueryError: The range is malformed or wider than 62 days, the view is
                not a calendar, or its start column is no longer a live date column.
        """
        window = _check_range(start, end)
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        view = await self._visible_view(ctx, table_id, view_id)
        if view.kind != "calendar":
            raise InvalidQueryError("view_id", "This view is not a calendar")
        columns = await self._columns(table)
        config = working(_live_config(view, columns), filters, search)
        calendar = config.calendar
        if calendar is None:
            raise InvalidQueryError("config.calendar", "Choose the date column the calendar uses")
        records, capped = await self._in_range(
            ctx, table_id, columns, config, calendar, window, cap=MAX_CALENDAR_RECORDS
        )
        undated = await virtual_table_repo.count_records(
            self.db,
            table_id=table_id,
            organization_id=ctx.organization_id,
            filters=[
                *_filters(columns, config.filters),
                FilterClause(
                    column_id=calendar.date_field,
                    kind=COLUMN_TYPES[self._column(columns, calendar.date_field).type].kind,
                    op="is_null",
                    value=True,
                ),
            ],
            search=_search(columns, config.search),
            cap=MAX_COUNT,
        )
        layers = [
            await self._layer(ctx, layer, window, own_view=view_id) for layer in calendar.layers
        ]
        return CalendarRead(
            view_id=view_id,
            date_field=calendar.date_field,
            end_field=calendar.end_field,
            records=records,
            capped=capped,
            undated=min(undated, MAX_COUNT),
            layers=layers,
        )

    @staticmethod
    def _column(columns: Sequence[ColumnDef], column_id: UUID) -> ColumnDef:
        return next(column for column in columns if column.id == column_id)

    async def _in_range(
        self,
        ctx: Principal,
        table_id: UUID,
        columns: list[ColumnDef],
        config: TableViewConfig,
        calendar: CalendarConfig,
        window: _Range,
        *,
        cap: int,
    ) -> tuple[list[CalendarRecord], bool]:
        """The records of one calendar in `window`, at most `cap`, and whether there were more."""
        start_column = self._column(columns, calendar.date_field)
        kind = COLUMN_TYPES[start_column.type].kind
        low, high, closing = window.bounds(kind)
        base = _filters(columns, config.filters)
        starting = [
            *base,
            FilterClause(column_id=start_column.id, kind=kind, op="gte", value=low),
            FilterClause(column_id=start_column.id, kind=kind, op=closing, value=high),
        ]
        queries = [starting]
        if calendar.end_field is not None:
            queries.append(
                [
                    *base,
                    FilterClause(column_id=start_column.id, kind=kind, op="lt", value=low),
                    FilterClause(column_id=calendar.end_field, kind=kind, op="gte", value=low),
                ]
            )
        found, capped = await self._collect(
            ctx,
            table_id,
            queries,
            search=_search(columns, config.search),
            sort=SortClause(direction="asc", column_id=start_column.id, kind=kind),
            cap=cap,
        )
        read = await read_through(self.db, ctx, columns, found)
        start_key = str(calendar.date_field)
        end_key = str(calendar.end_field) if calendar.end_field is not None else None
        return [
            CalendarRecord(
                id=record.id,
                revision=record.revision,
                title=_title(record, columns, calendar.title_field),
                start=str(record.values[start_key]),
                end=(
                    str(record.values[end_key])
                    if end_key is not None and record.values.get(end_key) is not None
                    else None
                ),
                color=_colour(record, columns, calendar.color_by),
            )
            for record in read
            if record.values.get(start_key) is not None
        ], capped

    async def _collect(
        self,
        ctx: Principal,
        table_id: UUID,
        queries: Sequence[list[FilterClause]],
        *,
        search: SearchClause | None,
        sort: SortClause,
        cap: int,
    ) -> tuple[list[RecordRead], bool]:
        """The records matching any of `queries`, each once, at most `cap`, and whether more did.

        Each query is a conjunction, so a disjunction - a span that starts in the range
        or one that started before it and has not ended - is several queries merged.
        """
        found: dict[UUID, RecordRead] = {}
        for filters in queries:
            skip = 0
            while True:
                rows = await virtual_table_repo.list_records(
                    self.db,
                    table_id=table_id,
                    organization_id=ctx.organization_id,
                    filters=filters,
                    search=search,
                    sort=sort,
                    skip=skip,
                    limit=_PAGE + 1,
                )
                page = [RecordRead.model_validate(row) for row in rows[:_PAGE]]
                room = cap - len(found)
                for record in page[:room]:
                    found.setdefault(record.id, record)
                if len(page) > room or (len(rows) > _PAGE and len(found) >= cap):
                    return list(found.values()), True
                if len(rows) <= _PAGE:
                    break
                skip += _PAGE
        return list(found.values()), False

    async def _layer(
        self, ctx: Principal, layer: CalendarLayer, window: _Range, *, own_view: UUID
    ) -> CalendarLayerRead:
        if isinstance(layer, CalendarTasksLayer):
            return await self._tasks_layer(ctx, window)
        if isinstance(layer, CalendarRunsLayer):
            return await self._runs_layer(ctx, window)
        key = f"view:{layer.view_id}"
        hidden = CalendarLayerRead(key=key, kind="view", label="", available=False)
        if layer.view_id == own_view:
            return hidden
        try:
            bound = await self.find_view(ctx, layer.view_id)
        except NotFoundError, TableArchivedError:
            return hidden
        calendar = bound.config.calendar
        if bound.view.kind != "calendar" or calendar is None:
            return hidden
        table = await virtual_table_repo.get_table(
            self.db, bound.table_id, organization_id=ctx.organization_id
        )
        records, capped = await self._in_range(
            ctx,
            bound.table_id,
            bound.columns,
            bound.config,
            calendar,
            window,
            cap=MAX_LAYER_ITEMS,
        )
        return CalendarLayerRead(
            key=key,
            kind="view",
            label=table.name if table is not None else bound.view.name,
            available=True,
            capped=capped,
            items=[
                CalendarLayerItem(
                    id=str(record.id),
                    title=record.title,
                    start=record.start,
                    end=record.end,
                    color=record.color,
                    table_id=bound.table_id,
                    record_id=record.id,
                )
                for record in records
            ],
        )

    async def _tasks_layer(self, ctx: Principal, window: _Range) -> CalendarLayerRead:
        """The viewer's open tasks due in the range: on their own board, or assigned to them."""
        from app.services.task_access import board_allows

        boards = sorted(
            await task_repo.boards(self.db, ctx.organization_id),
            key=lambda board: not _owns(ctx, board),
        )
        # Every board's table in one read, and the viewer's groups in another, so
        # boards out of their reach cost no query each (#3959 review): another
        # person's private board, a group they are not in, an archived table.
        tables = {
            table.id: table
            for table in await virtual_table_repo.get_tables_by_ids(
                self.db, [board.table_id for board in boards], organization_id=ctx.organization_id
            )
            if table.archived_at is None
        }
        groups = (
            set()
            if ctx.user_id is None
            else await group_repo.member_group_ids(
                self.db, organization_id=ctx.organization_id, user_id=ctx.user_id
            )
        )
        candidates = [
            board for board in boards if board.table_id in tables and _may_reach(ctx, board, groups)
        ]
        items: list[CalendarLayerItem] = []
        capped = False
        read = 0
        low, high, _closing = window.bounds(SqlKind.DATETIME)
        for board in candidates:
            if read >= MAX_TASK_BOARDS or len(items) >= MAX_LAYER_ITEMS:
                # A board left unread may hold a task due in the range: the layer
                # says it is incomplete rather than look complete.
                capped = True
                break
            # The full check still decides: the filter above only skips the boards
            # it would refuse without a query.
            if not await board_allows(self.db, ctx, board, Perm.TABLES_VIEW):
                continue
            table = tables[board.table_id]
            read += 1
            due = UUID(board.column_ids["due_at"])
            mine = _owns(ctx, board)
            person = board.column_ids["assignee_user_id"]
            title = board.column_ids["title"]
            status = board.column_ids["status"]
            closed = {board.status_ids["done"], board.status_ids["cancelled"]}
            # Paged rather than limited once: closed tasks and other people's take rows
            # the SQL limit would count, and would hide open ones due later (Codex on #3959).
            skip = 0
            full = False
            while skip < MAX_TASK_ROWS:
                rows = await virtual_table_repo.list_records(
                    self.db,
                    table_id=table.id,
                    organization_id=ctx.organization_id,
                    filters=[
                        FilterClause(column_id=due, kind=SqlKind.DATETIME, op="gte", value=low),
                        FilterClause(column_id=due, kind=SqlKind.DATETIME, op="lt", value=high),
                    ],
                    search=None,
                    sort=SortClause(direction="asc", column_id=due, kind=SqlKind.DATETIME),
                    skip=skip,
                    limit=_PAGE,
                )
                for row in rows:
                    values = row.values
                    if values.get(status) in closed:
                        continue
                    if not mine and values.get(person) != str(ctx.subject_id):
                        continue
                    if len(items) >= MAX_LAYER_ITEMS:
                        full = True
                        break
                    items.append(
                        CalendarLayerItem(
                            id=str(row.id),
                            title=str(values.get(title) or ""),
                            start=str(values[str(due)]),
                            table_id=table.id,
                            record_id=row.id,
                        )
                    )
                if full or len(rows) < _PAGE:
                    break
                skip += _PAGE
            else:
                full = True
            capped = capped or full
        return CalendarLayerRead(
            key="my_tasks", kind="my_tasks", label="", available=True, capped=capped, items=items
        )

    async def _runs_layer(self, ctx: Principal, window: _Range) -> CalendarLayerRead:
        """The routine fires and scheduled task work in the range, for agents the viewer sees.

        A caller without `agents:view`, held and allowed to the key, sees no agent at
        all: owning one or its being organization-visible does not widen a key that
        may not read agents (Codex on #3959).
        """
        if not (
            PrincipalService.holds(ctx, Perm.AGENTS_VIEW)
            and PrincipalService.key_allows(ctx, Perm.AGENTS_VIEW)
        ):
            return CalendarLayerRead(key="agent_runs", kind="agent_runs", label="", available=False)
        query = await AuthorizationService(self.db).filter_query(
            ctx,
            Action.AGENTS_VIEW,
            agent_trigger_repo.scheduled_before_select(
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                before=window.end,
            ),
        )
        rows = await agent_trigger_repo.scheduled_before(self.db, query, limit=MAX_ROUTINES)
        links = {
            link.trigger_id: link
            for link in await task_repo.for_triggers(self.db, [trigger.id for trigger, _ in rows])
        }
        durations = await agent_run_repo.recent_trigger_durations(
            self.db, trigger_ids=[trigger.id for trigger, _ in rows], per_trigger=_RECENT_RUNS
        )
        may_run: dict[UUID, bool] = {}
        may_edit: dict[UUID, bool] = {}
        items: list[CalendarLayerItem] = []
        capped = len(rows) >= MAX_ROUTINES
        for trigger, agent in rows:
            link = links.get(trigger.id)
            task = await self._task_of(ctx, link) if link is not None else None
            if link is not None and task is None:
                # Work for a task the viewer may not see stays as hidden as the task.
                continue
            if agent.id not in may_run:
                may_run[agent.id] = (
                    await AuthorizationService(self.db).authorize(
                        ctx, *action_and_target(AGENT.key, agent, Perm.AGENTS_RUN)
                    )
                ).allowed
                may_edit[agent.id] = (
                    await AuthorizationService(self.db).authorize(
                        ctx, *action_and_target(AGENT.key, agent, Perm.AGENTS_EDIT)
                    )
                ).allowed
            manages = may_run[agent.id] and (
                may_edit[agent.id] or trigger.created_by_user_id == ctx.subject_id
            )
            seconds = durations.get(trigger.id)
            run = CalendarAgentRun(
                trigger_id=trigger.id,
                agent_id=agent.id,
                agent_name=agent.name,
                agent_slug=agent.slug,
                agent_has_avatar=agent.has_avatar,
                agent_avatar_color=agent.avatar_color,
                one_shot=trigger.one_shot,
                expected_seconds=round(statistics.median(seconds)) if seconds else None,
                task_id=link.record_id if link is not None else None,
                task_table_id=task[0] if task is not None else None,
                can_run=manages,
                can_move=task is not None and task[1],
            )
            fires, more = _fires(trigger, window)
            # An hourly routine over a week fires past the per-routine limit: the
            # schedule shown is not the whole one, and the reader is told.
            capped = capped or more
            for fire in fires:
                if len(items) >= MAX_LAYER_ITEMS:
                    capped = True
                    break
                items.append(
                    CalendarLayerItem(
                        id=f"{trigger.id}:{_instant(fire)}",
                        title=trigger.name or agent.name,
                        start=_instant(fire),
                        table_id=run.task_table_id,
                        record_id=run.task_id,
                        run=run,
                    )
                )
        return CalendarLayerRead(
            key="agent_runs",
            kind="agent_runs",
            label="",
            available=True,
            capped=capped,
            items=items,
        )

    async def _task_of(self, ctx: Principal, link: TaskLink) -> tuple[UUID, bool] | None:
        """The table of the task `link` schedules and whether `ctx` may edit it; None if hidden."""
        from app.services.task_access import board_allows

        board = await self.db.get(TaskBoard, link.board_id)
        if board is None or not await board_allows(self.db, ctx, board, Perm.TABLES_VIEW):
            return None
        return board.table_id, await board_allows(self.db, ctx, board, Perm.TABLES_EDIT)


def _owns(ctx: Principal, board: TaskBoard) -> bool:
    return board.scope_kind == "private" and board.scope_id == ctx.subject_id


def _may_reach(ctx: Principal, board: TaskBoard, groups: set[UUID]) -> bool:
    """False for a board `board_allows` would refuse whatever it read: someone else's
    private board, another group's, another organization's. Agent and project boards
    need their grants read, so they pass to the full check."""
    if board.scope_kind == "private":
        return board.scope_id == ctx.user_id
    if board.scope_kind == "group":
        return board.scope_id in groups
    if board.scope_kind == "organization":
        return board.scope_id == ctx.organization_id
    return True


def _fires(trigger: AgentTrigger, window: _Range) -> tuple[list[datetime], bool]:
    """When `trigger` fires inside `window`, from its next fire on, at most `MAX_FIRES_PER_ROUTINE`,
    and whether more fires in the window were left out for that limit.

    A window later than the next fire starts at its own first fire: walking there one
    occurrence at a time would take an every-minute routine 43,200 steps to reach a
    month ahead, none of them shown (Codex on #3959).
    """
    from app.core.cron import schedule_next

    fire = trigger.next_fire_at
    if fire is not None and fire < window.start and not trigger.one_shot:
        if trigger.schedule_kind == "interval" and trigger.interval_seconds:
            step = timedelta(seconds=trigger.interval_seconds)
            fire += -((fire - window.start) // step) * step
        else:
            # The first fire strictly after the instant before the window starts.
            fire = schedule_next(
                schedule_kind=trigger.schedule_kind,
                interval_seconds=trigger.interval_seconds,
                cron_expression=trigger.cron_expression,
                now=window.start - timedelta(microseconds=1),
                time_zone=trigger.time_zone,
            )
    fires: list[datetime] = []
    while fire is not None and fire < window.end and len(fires) < MAX_FIRES_PER_ROUTINE:
        # A routine has ended once `ends_at` has come, so a fire from then on never happens.
        if trigger.ends_at is not None and fire >= trigger.ends_at:
            break
        if fire >= window.start:
            fires.append(fire)
        if trigger.one_shot:
            break
        fire = schedule_next(
            schedule_kind=trigger.schedule_kind,
            interval_seconds=trigger.interval_seconds,
            cron_expression=trigger.cron_expression,
            now=fire,
            time_zone=trigger.time_zone,
        )
    more = (
        len(fires) >= MAX_FIRES_PER_ROUTINE
        and fire is not None
        and fire < window.end
        and (trigger.ends_at is None or fire < trigger.ends_at)
    )
    return fires, more


def agenda_gaps(tasks: CalendarLayerRead, runs: CalendarLayerRead) -> list[str]:
    """What an agenda leaves out, in words an answer can repeat (#3959 review).

    A day read from it alone looked complete: meetings are in a calendar
    connection, a task due yesterday is not due in the range, and a part the
    person may not read or that holds more than it lists says so only in a flag.
    """
    gaps = [
        "Meetings: read them from the person's calendar connection.",
        "Open tasks that were due before the range.",
    ]
    for layer, what in ((tasks, "tasks"), (runs, "scheduled agent runs")):
        if not layer.available:
            gaps.append(f"The person's {what}: they may not be read here.")
        elif layer.capped:
            gaps.append(f"Some of the {what}: more fall in the range than one read lists.")
    return gaps
