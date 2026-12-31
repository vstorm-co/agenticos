"""A board run in sprints: where the current one stands, and completing it (#3900).

A kanban view's `kanban.sprint` names a link column to a table of sprints, the
sprints' start and end date columns, and which of the board's lanes count as done.
The summary reads the sprint running on a day the caller names, in their time
zone: its records, its points (the board's sum column, else one per record), each
person's share, and a burndown worked out from the records' status history. Its
scope and points are the records' as they are now; history says only when each
record reached a done lane and when it left one.

Completing a sprint moves each record the caller saw unfinished to the next
sprint, or back to the backlog, one revision-checked write at a time: a record
someone changed since is left where it is and named in the answer.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.exceptions import AppException, NotFoundError
from app.core.permissions import Perm
from app.db.models.virtual_table import VirtualTable
from app.repositories import virtual_table_repo
from app.repositories.virtual_table import CellChange, SortClause
from app.schemas.table_view import (
    MAX_SPRINT_OPEN,
    MAX_SPRINT_RECORDS,
    BurndownPoint,
    KanbanConfig,
    SprintAssignee,
    SprintComplete,
    SprintCompleteResult,
    SprintConfig,
    SprintMove,
    SprintMoveFailure,
    SprintMoveRefusal,
    SprintRead,
    SprintRecord,
    SprintRef,
    TableViewConfig,
)
from app.schemas.virtual_table import ColumnDef, RecordFilter, RecordRead, RecordUpdate
from app.services.authz.types import Principal
from app.services.virtual_tables.calendar import _title
from app.services.virtual_tables.exceptions import InvalidQueryError, RevisionConflictError
from app.services.virtual_tables.records import RecordOperations, _filters, _search
from app.services.virtual_tables.table_views import _live_config, sprint_dates_problem
from app.services.virtual_tables.timeline import TimelineOperations

MAX_SPRINTS = 500
"""The most running and upcoming sprints one board's sprints table is read for."""


@dataclass(frozen=True)
class _Board:
    """A sprint board as it stands: its columns, its settings and its sprints table."""

    table: VirtualTable
    columns: list[ColumnDef]
    config: TableViewConfig
    kanban: KanbanConfig
    sprint: SprintConfig
    group_by: UUID
    sprints_table: VirtualTable
    sprint_columns: list[ColumnDef]


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        raise InvalidQueryError("time_zone", "That is not a known time zone") from None


def _date(value: object) -> date | None:
    return date.fromisoformat(value) if isinstance(value, str) else None


def _sprint_ref(board: _Board, row: RecordRead) -> SprintRef | None:
    """`row` as a sprint, or None when either of its dates is missing or out of order."""
    start = _date(row.values.get(str(board.sprint.start_field)))
    end = _date(row.values.get(str(board.sprint.end_field)))
    if start is None or end is None or start > end:
        return None
    return SprintRef(
        record_id=row.id, name=_title(row, board.sprint_columns, None), start=start, end=end
    )


def _running(sprints: list[SprintRef], on: date) -> SprintRef | None:
    """The sprint running on `on`; of overlapping ones, the one that started last."""
    running = [sprint for sprint in sprints if sprint.start <= on <= sprint.end]
    return max(running, key=lambda sprint: sprint.start, default=None)


def _following(sprints: list[SprintRef], after: date) -> SprintRef | None:
    later = [sprint for sprint in sprints if sprint.start > after]
    return min(later, key=lambda sprint: sprint.start, default=None)


def _points(record: RecordRead, sum_field: UUID | None) -> float:
    if sum_field is None:
        return 1.0
    value = record.values.get(str(sum_field))
    return float(value) if isinstance(value, int | float) else 0.0


def _status_at(changes: list[CellChange], current: str | None, moment: datetime) -> str | None:
    """The record's lane at `moment`, from its changes to the lane column in revision order.

    A record with no change on record never moved, so it holds its lane now. A change
    happened no earlier than the one before it, whatever its transaction's start time
    says, so each is placed at the latest time seen so far.
    """
    if not changes:
        return current
    status = changes[0].before
    happened = changes[0].at
    for change in changes:
        happened = max(happened, change.at)
        if happened >= moment:
            break
        status = change.after
    return status


def _burndown(
    records: list[RecordRead],
    history: dict[UUID, list[CellChange]],
    *,
    lane_key: str,
    done: set[str],
    sum_field: UUID | None,
    sprint: SprintRef,
    on: date,
    zone: ZoneInfo,
) -> list[BurndownPoint]:
    total = sum(_points(record, sum_field) for record in records)
    days = (sprint.end - sprint.start).days + 1
    last = min(on, sprint.end)
    points: list[BurndownPoint] = []
    for index in range((last - sprint.start).days + 1):
        day = sprint.start + timedelta(days=index)
        moment = datetime.combine(day + timedelta(days=1), time(), tzinfo=zone)
        finished = sum(
            _points(record, sum_field)
            for record in records
            if _status_at(history.get(record.id, []), _lane(record, lane_key), moment) in done
        )
        steady = total * (1 - index / (days - 1)) if days > 1 else 0.0
        points.append(BurndownPoint(day=day, remaining=total - finished, ideal=steady))
    return points


def _lane(record: RecordRead, lane_key: str) -> str | None:
    value = record.values.get(lane_key)
    return value if isinstance(value, str) else None


class SprintOperations(TimelineOperations):
    """Reading a sprint board's current sprint, and completing one."""

    async def read_sprint(
        self, ctx: Principal, table_id: UUID, view_id: UUID, *, on: date, time_zone: str
    ) -> SprintRead:
        """Where the sprint running on `on` stands, its days ending at midnight in `time_zone`.

        The view's own filters and search narrow the sprint's records, as they narrow
        the board.

        Raises:
            NotFoundError: The table or view is not one `ctx` may see.
            InvalidQueryError: The time zone is unknown, the view is not a kanban board
                run in sprints, or its sprints table can no longer be read or no longer
                has its date columns.
        """
        zone = _zone(time_zone)
        board = await self._board(ctx, table_id, view_id, Perm.TABLES_VIEW)
        sprints = await self._sprints(ctx, board, ending_from=on)
        current = _running(sprints, on)
        following = _following(sprints, current.end if current is not None else on)
        unit = "points" if board.kanban.card_sum_field is not None else "records"
        if current is None:
            return SprintRead(
                view_id=view_id,
                sprint=None,
                next_sprint=following,
                day=None,
                days=None,
                unit=unit,
                total=0,
                done=0,
                records=0,
                open_records=[],
                burndown=[],
                assignees=[],
                capped=False,
            )
        records, capped = await self._sprint_records(ctx, board, current.record_id)
        lane_key = str(board.group_by)
        done = {str(lane) for lane in board.sprint.done_lanes}
        sum_field = board.kanban.card_sum_field
        history = defaultdict[UUID, list[CellChange]](list)
        for change in await virtual_table_repo.cell_history(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table_id,
            record_ids=[record.id for record in records],
            column_key=lane_key,
        ):
            history[change.record_id].append(change)
        finished = {record.id for record in records if _lane(record, lane_key) in done}
        unfinished, open_capped = await self._open_records(ctx, board, current.record_id)
        return SprintRead(
            view_id=view_id,
            sprint=current,
            next_sprint=following,
            day=min((on - current.start).days + 1, (current.end - current.start).days + 1),
            days=(current.end - current.start).days + 1,
            unit=unit,
            total=sum(_points(record, sum_field) for record in records),
            done=sum(_points(record, sum_field) for record in records if record.id in finished),
            records=len(records),
            open_records=[
                SprintRecord(record_id=record.id, revision=record.revision) for record in unfinished
            ],
            open_capped=open_capped,
            burndown=_burndown(
                records,
                history,
                lane_key=lane_key,
                done=done,
                sum_field=sum_field,
                sprint=current,
                on=on,
                zone=zone,
            ),
            assignees=self._assignees(board, records, finished),
            capped=capped,
        )

    async def complete_sprint(
        self, ctx: Principal, table_id: UUID, view_id: UUID, data: SprintComplete
    ) -> SprintCompleteResult:
        """Move each named record out of `data.sprint_id`, into `data.move_to` or the backlog.

        Each record is written on its own, against the revision the caller saw, so one
        that changed since stays where it is and is reported, and the rest still move.

        Raises:
            NotFoundError: The table or view is not one `ctx` may see.
            AuthorizationError: The caller may not edit the table.
            InvalidQueryError: The view is not a board run in sprints, or the sprint or
                the one to move to is not one of its sprints.
        """
        board = await self._board(ctx, table_id, view_id, Perm.TABLES_EDIT)
        # Each named sprint is read on its own: a list of them stops at MAX_SPRINTS, and
        # a sprint past it is still one of the board's (#3959 review).
        if await self._sprint(ctx, board, data.sprint_id) is None:
            raise InvalidQueryError("sprint_id", "That is not a sprint of this board")
        if data.move_to is not None and (
            data.move_to == data.sprint_id or await self._sprint(ctx, board, data.move_to) is None
        ):
            raise InvalidQueryError("move_to", "Choose another sprint of this board")
        writer = RecordOperations(self.db)
        moved: list[UUID] = []
        failed: list[SprintMoveFailure] = []
        for move in data.records:
            refusal = await self._move(ctx, writer, board, move, data)
            if refusal is None:
                moved.append(move.record_id)
            else:
                failed.append(
                    SprintMoveFailure(record_id=move.record_id, code=refusal[0], message=refusal[1])
                )
        return SprintCompleteResult(moved=moved, failed=failed)

    async def _move(
        self,
        ctx: Principal,
        writer: RecordOperations,
        board: _Board,
        move: SprintMove,
        data: SprintComplete,
    ) -> tuple[SprintMoveRefusal, str] | None:
        """Move one record out of the sprint in its own savepoint, or say why it stayed.

        A refused write is an expected answer for one record, not for the request, so
        its savepoint rolls back and the next record is tried.
        """
        link_key, leaving = str(board.sprint.link_field), str(data.sprint_id)
        try:
            async with self.db.begin_nested():
                record = await writer.get_record(ctx, board.table.id, move.record_id)
                linked = [str(item) for item in record.values.get(link_key) or []]
                if leaving not in linked:
                    return "not_in_sprint", "It is no longer in this sprint"
                kept = [item for item in linked if item != leaving]
                if data.move_to is not None and str(data.move_to) not in kept:
                    kept.append(str(data.move_to))
                await writer.update_record(
                    ctx,
                    board.table.id,
                    move.record_id,
                    RecordUpdate(
                        # An emptied link is cleared, so the backlog's "no sprint" finds it.
                        values={link_key: kept or None},
                        expected_revision=move.expected_revision,
                    ),
                )
        except RevisionConflictError as error:
            return "revision_conflict", error.message
        except NotFoundError as error:
            return "not_found", error.message
        except AppException as error:
            return "refused", error.message
        return None

    async def _board(
        self, ctx: Principal, table_id: UUID, view_id: UUID, permission: Perm
    ) -> _Board:
        table = await self._load_table(ctx, table_id, permission)
        view = await self._visible_view(ctx, table_id, view_id)
        if view.kind != "kanban":
            raise InvalidQueryError("view_id", "This view is not a kanban board")
        columns = await self._columns(table)
        config = _live_config(view, columns)
        kanban = config.kanban
        sprint = kanban.sprint if kanban is not None else None
        # A live config keeps the sprint only while its link column is a live link.
        linked = next(
            (
                column.link_table_id
                for column in columns
                if sprint is not None and column.id == sprint.link_field
            ),
            None,
        )
        if kanban is None or sprint is None or config.group_by is None or linked is None:
            raise InvalidQueryError("config.kanban.sprint", "This board is not run in sprints")
        try:
            sprints_table = await self._load_table(ctx, linked, Perm.TABLES_VIEW)
        except NotFoundError:
            raise InvalidQueryError(
                "config.kanban.sprint.link_field", "You cannot see the table of sprints"
            ) from None
        sprint_columns = await self._columns(sprints_table)
        problem = sprint_dates_problem(sprint, sprint_columns)
        if problem is not None:
            raise InvalidQueryError("config.kanban.sprint.start_field", problem)
        return _Board(
            table=table,
            columns=columns,
            config=config,
            kanban=kanban,
            sprint=sprint,
            group_by=config.group_by,
            sprints_table=sprints_table,
            sprint_columns=sprint_columns,
        )

    async def _sprints(
        self, ctx: Principal, board: _Board, *, ending_from: date
    ) -> list[SprintRef]:
        """The board's sprints with both dates that end on `ending_from` or later.

        Filtered by date in the query, so the running and the next sprint are found
        however many past sprints the table keeps (#3959 review).
        """
        still_on = RecordFilter(
            column_id=board.sprint.end_field, op="gte", value=ending_from.isoformat()
        )
        rows, _ = await self._collect(
            ctx,
            board.sprints_table.id,
            [_filters(board.sprint_columns, [still_on])],
            search=None,
            sort=SortClause(direction="asc"),
            cap=MAX_SPRINTS,
        )
        return [sprint for row in rows if (sprint := _sprint_ref(board, row)) is not None]

    async def _sprint(self, ctx: Principal, board: _Board, record_id: UUID) -> SprintRef | None:
        """One sprint of the board by id, or None when it is not one with both dates."""
        row = await virtual_table_repo.get_record(
            self.db,
            record_id,
            table_id=board.sprints_table.id,
            organization_id=ctx.organization_id,
        )
        return None if row is None else _sprint_ref(board, RecordRead.model_validate(row))

    async def _sprint_records(
        self, ctx: Principal, board: _Board, sprint_id: UUID
    ) -> tuple[list[RecordRead], bool]:
        config = board.config
        in_sprint = RecordFilter(
            column_id=board.sprint.link_field, op="contains", value=str(sprint_id)
        )
        return await self._collect(
            ctx,
            board.table.id,
            [_filters(board.columns, [*config.filters, in_sprint])],
            search=_search(board.columns, config.search),
            sort=SortClause(direction="asc"),
            cap=MAX_SPRINT_RECORDS,
        )

    async def _open_records(
        self, ctx: Principal, board: _Board, sprint_id: UUID
    ) -> tuple[list[RecordRead], bool]:
        """The sprint's records outside its done lanes, read apart from the summary's sample.

        Completing the sprint moves these: the summary stops at its first records, and
        an unfinished one past them would otherwise never be offered (#3959 review). A
        record in no lane is unfinished, and `ne` does not match an empty cell, so it is
        a second query.
        """
        config = board.config
        lane = board.group_by
        in_sprint = RecordFilter(
            column_id=board.sprint.link_field, op="contains", value=str(sprint_id)
        )
        base = [*config.filters, in_sprint]
        outside = [
            RecordFilter(column_id=lane, op="ne", value=str(done))
            for done in board.sprint.done_lanes
        ]
        return await self._collect(
            ctx,
            board.table.id,
            [
                _filters(board.columns, [*base, *outside]),
                _filters(
                    board.columns, [*base, RecordFilter(column_id=lane, op="is_null", value=True)]
                ),
            ],
            search=_search(board.columns, config.search),
            sort=SortClause(direction="asc"),
            cap=MAX_SPRINT_OPEN,
        )

    @staticmethod
    def _assignees(
        board: _Board, records: list[RecordRead], finished: set[UUID]
    ) -> list[SprintAssignee]:
        field = board.sprint.assignee_field
        if field is None:
            return []
        key, sum_field = str(field), board.kanban.card_sum_field
        totals: dict[UUID | None, list[float]] = {}
        for record in records:
            value = record.values.get(key)
            person = UUID(value) if isinstance(value, str) else None
            share = totals.setdefault(person, [0.0, 0.0])
            share[0] += _points(record, sum_field)
            if record.id in finished:
                share[1] += _points(record, sum_field)
        return sorted(
            (
                SprintAssignee(user_id=person, total=total, done=done)
                for person, (total, done) in totals.items()
            ),
            key=lambda share: -share.total,
        )
