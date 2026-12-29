"""A timeline view's records over one visible range: bars, markers and what has no end.

A bar has a start and an end and is read when its span touches the range; a
marker has only an end and is read when that end falls in the range. A record with
no end cannot be drawn, so it is listed apart, up to `MAX_UNSCHEDULED`, with a count.
Each record is read through its links as the viewer, so its owner, status, progress
and the records blocking it come back as the table itself would show them.
"""

from datetime import datetime, timedelta
from uuid import UUID

from app.services.authz.types import Principal
from app.core.permissions import Perm
from app.repositories import virtual_table_repo
from app.repositories.virtual_table import FilterClause, SortClause
from app.schemas.table_view import TimelineConfig, TimelineItem, TimelineRead
from app.schemas.virtual_table import MAX_COUNT, ColumnDef, RecordRead
from app.services.virtual_tables.calendar import (
    CalendarOperations,
    _check_range,
    _title,
    working,
)
from app.services.virtual_tables.computed import read_through
from app.services.virtual_tables.exceptions import InvalidQueryError
from app.services.virtual_tables.records import _filters, _search
from app.services.virtual_tables.table_views import _live_config
from app.services.virtual_tables.types import COLUMN_TYPES

MAX_TIMELINE_RECORDS = 500
"""The most bars and markers one timeline read returns; more sets `capped`."""
MAX_UNSCHEDULED = 100
"""The most records without an end one read lists."""
MAX_TIMELINE_SPAN = timedelta(days=400)
"""The widest range one read covers: four quarters with room either side."""


class TimelineOperations(CalendarOperations):
    """Reading a timeline view over a range."""

    async def read_timeline(
        self,
        ctx: Principal,
        table_id: UUID,
        view_id: UUID,
        *,
        start: datetime,
        end: datetime,
        filters: str | None = None,
        search: str | None = None,
    ) -> TimelineRead:
        """The view's bars and markers touching `[start, end)`, and its records with no end.

        The view's filters and search narrow every part, as they do in every other
        kind; `filters` (JSON) or `search`, given, replace the saved ones.

        Raises:
            NotFoundError: The table or view is not one `ctx` may see.
            InvalidQueryError: The range is malformed or wider than 400 days, the view
                is not a timeline, or its start or end column no longer fits.
        """
        window = _check_range(
            start, end, longest=MAX_TIMELINE_SPAN, too_long="A timeline reads at most 400 days"
        )
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        view = await self._visible_view(ctx, table_id, view_id)
        if view.kind != "timeline":
            raise InvalidQueryError("view_id", "This view is not a timeline")
        columns = await self._columns(table)
        config = working(_live_config(view, columns), filters, search)
        timeline = config.timeline
        if timeline is None:
            raise InvalidQueryError("config.timeline", "Choose the start and end columns")
        kind = COLUMN_TYPES[self._column(columns, timeline.start_field).type].kind
        low, high, closing = window.bounds(kind)
        base = _filters(columns, config.filters)
        searching = _search(columns, config.search)
        starts, ends = timeline.start_field, timeline.end_field
        found, capped = await self._collect(
            ctx,
            table_id,
            [
                [
                    *base,
                    FilterClause(column_id=starts, kind=kind, op=closing, value=high),
                    FilterClause(column_id=ends, kind=kind, op="gte", value=low),
                ],
                [
                    *base,
                    FilterClause(column_id=starts, kind=kind, op="is_null", value=True),
                    FilterClause(column_id=ends, kind=kind, op="gte", value=low),
                    FilterClause(column_id=ends, kind=kind, op=closing, value=high),
                ],
            ],
            search=searching,
            sort=SortClause(direction="asc", column_id=ends, kind=kind),
            cap=MAX_TIMELINE_RECORDS,
        )
        no_end = [*base, FilterClause(column_id=ends, kind=kind, op="is_null", value=True)]
        unscheduled, _ = await self._collect(
            ctx,
            table_id,
            [no_end],
            search=searching,
            sort=SortClause(direction="asc"),
            cap=MAX_UNSCHEDULED,
        )
        total = await virtual_table_repo.count_records(
            self.db,
            table_id=table_id,
            organization_id=ctx.organization_id,
            filters=no_end,
            search=searching,
            cap=MAX_COUNT,
        )
        return TimelineRead(
            view_id=view_id,
            items=await self._items(ctx, columns, timeline, found),
            capped=capped,
            unscheduled=await self._items(ctx, columns, timeline, unscheduled),
            unscheduled_total=min(total, MAX_COUNT),
        )

    async def _items(
        self,
        ctx: Principal,
        columns: list[ColumnDef],
        timeline: TimelineConfig,
        records: list[RecordRead],
    ) -> list[TimelineItem]:
        starts, ends = str(timeline.start_field), str(timeline.end_field)
        return [
            TimelineItem(
                record=record,
                title=_title(record, columns, timeline.title_field),
                shape=(
                    "unscheduled"
                    if record.values.get(ends) is None
                    else "marker"
                    if record.values.get(starts) is None
                    else "bar"
                ),
            )
            for record in await read_through(self.db, ctx, columns, records)
        ]
