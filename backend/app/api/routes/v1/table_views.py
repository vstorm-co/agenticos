"""Table Views routes: saved filters/sorts/groupings over one table's records.

No route here carries a `require(...)` gate, the same choice `virtual_tables.py`
makes for its own per-table routes: a view is scoped to one table, and access is
resolved against that table (`tables:view` to list, read or delete, `tables:edit`
to create or change one) rather than at the role level, so a Viewer holding an
explicit grant on one table is not refused before the service ever runs. Changing or
deleting a view additionally requires being its owner or holding a `tables:edit`
scope of `ALL`, and another member's private view may only be deleted; see
`TableViewRead.can_manage`. That refusal is a 404, not a 403:
whether a view exists and who may touch it are not disclosed to a caller who may
not, matching every other per-resource write in this package.

Every write here spends the same per-member table-write allowance a record write
does (`limit_table_write`, #1823): a saved view is a row the table's members can
create without bound otherwise.
"""

from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import Auth, TableViewSvc, limit_table_write
from app.api.public_api import ASSISTANT, PUBLIC
from app.schemas.table_view import (
    CalendarRead,
    SprintComplete,
    SprintCompleteResult,
    SprintRead,
    TableViewCreate,
    TableViewList,
    TableViewRead,
    TableViewUpdate,
    TimelineRead,
    ViewKind,
)
from app.schemas.virtual_table import ErrorEnvelope, SearchTerm

router = APIRouter()

_REFUSALS: dict[int | str, dict[str, Any]] = {
    404: {
        "model": ErrorEnvelope,
        "description": "No such table or view, or the caller may not manage it",
    },
    409: {"model": ErrorEnvelope, "description": "A view with this name already exists"},
    422: {"model": ErrorEnvelope, "description": "The request does not fit"},
}
_WRITE_REFUSALS: dict[int | str, dict[str, Any]] = {
    **_REFUSALS,
    429: {
        "model": ErrorEnvelope,
        "description": "Too many table writes in the last minute; see `Retry-After`",
    },
}
# A task board's default view is part of the board: refused (403) to a caller who may see
# it but not change the board.
_BOARD_VIEW_REFUSALS: dict[int | str, dict[str, Any]] = {
    **_WRITE_REFUSALS,
    403: {
        "model": ErrorEnvelope,
        "description": "A task board's default view, and this caller may not change the board",
    },
}
_UPDATE_REFUSALS: dict[int | str, dict[str, Any]] = {
    **_WRITE_REFUSALS,
    403: {
        "model": ErrorEnvelope,
        "description": "Only the view's owner shares it or makes it private, and a task "
        "board's default view is changed only by someone who may change the board",
    },
}


@router.get(
    "/{table_id}/views", response_model=TableViewList, responses=_REFUSALS, dependencies=[PUBLIC]
)
async def list_views(
    table_id: UUID,
    service: TableViewSvc,
    ctx: Auth,
    kind: ViewKind | None = Query(None, description="Only views saved for this kind"),
    skip: int = Query(0, ge=0, description="Views to skip"),
    limit: int = Query(50, ge=1, le=100, description="Max views to return"),
) -> Any:
    """The caller's own views plus the shared ones, under this table.

    Their own views come first, then the shared ones, each by name. `total` counts
    every view across all pages.
    """
    return await service.list_views(ctx, table_id, kind=kind, skip=skip, limit=limit)


@router.post(
    "/{table_id}/views",
    response_model=TableViewRead,
    status_code=status.HTTP_201_CREATED,
    responses=_WRITE_REFUSALS,
    dependencies=[ASSISTANT, Depends(limit_table_write)],
)
async def create_view(
    table_id: UUID, data: TableViewCreate, service: TableViewSvc, ctx: Auth
) -> Any:
    """Save a view. Creating one is a table-edit action."""
    return await service.create_view(ctx, table_id, data)


@router.get("/{table_id}/views/{view_id}", response_model=TableViewRead, responses=_REFUSALS)
async def get_view(table_id: UUID, view_id: UUID, service: TableViewSvc, ctx: Auth) -> Any:
    """One view."""
    return await service.get_view(ctx, table_id, view_id)


@router.patch(
    "/{table_id}/views/{view_id}",
    response_model=TableViewRead,
    responses=_UPDATE_REFUSALS,
    dependencies=[ASSISTANT, Depends(limit_table_write)],
)
async def update_view(
    table_id: UUID, view_id: UUID, data: TableViewUpdate, service: TableViewSvc, ctx: Auth
) -> Any:
    """Rename, reconfigure or reshare a view.

    Refused (404) to anyone but its owner or a caller whose `tables:edit` scope is `ALL`,
    and another member's private view to everyone, `ALL` scope included. Only the owner
    changes its `visibility`, and only someone who may change a task board changes its
    default view (403).
    """
    return await service.update_view(ctx, table_id, view_id, data)


@router.delete(
    "/{table_id}/views/{view_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=_BOARD_VIEW_REFUSALS,
    dependencies=[ASSISTANT, Depends(limit_table_write)],
)
async def delete_view(table_id: UUID, view_id: UUID, service: TableViewSvc, ctx: Auth) -> None:
    """Delete a view. Refused (404) to anyone but its owner or a caller with `tables:edit` `ALL`."""
    await service.delete_view(ctx, table_id, view_id)


WorkingFilters = Annotated[
    str | None,
    Query(
        max_length=20_000,
        description="The filters on screen, as a JSON list of `RecordQuery` filters. Given, "
        "they replace the view's saved ones, so an unsaved change narrows the read too",
    ),
]
WorkingSearch = Annotated[
    SearchTerm | None,
    Query(description="The search on screen; given, it replaces the view's, and empty is none"),
]


@router.get(
    "/{table_id}/views/{view_id}/calendar",
    response_model=CalendarRead,
    responses=_REFUSALS,
    dependencies=[PUBLIC],
)
async def read_calendar(
    table_id: UUID,
    view_id: UUID,
    service: TableViewSvc,
    ctx: Auth,
    start: datetime = Query(
        alias="from", description="Where the visible range starts, with a time zone offset"
    ),
    end: datetime = Query(
        alias="to", description="Where it ends, exclusive; at most 62 days after `from`"
    ),
    filters: WorkingFilters = None,
    search: WorkingSearch = None,
) -> Any:
    """A calendar view's records in one visible range, and its layers.

    Records come back when their start, or their span from start to end, falls in
    the range, up to 500 (`capped` says there were more). A `date` column compares
    by the dates of `from` and `to` in their own offset, a `datetime` column by the
    instants. `undated` counts what the view matches with no start. Each layer is
    read with the caller's own access; one the caller may not read comes back with
    `available: false` and no items.
    """
    return await service.read_calendar(
        ctx, table_id, view_id, start=start, end=end, filters=filters, search=search
    )


@router.get(
    "/{table_id}/views/{view_id}/timeline",
    response_model=TimelineRead,
    responses=_REFUSALS,
    dependencies=[PUBLIC],
)
async def read_timeline(
    table_id: UUID,
    view_id: UUID,
    service: TableViewSvc,
    ctx: Auth,
    start: datetime = Query(
        alias="from", description="Where the visible range starts, with a time zone offset"
    ),
    end: datetime = Query(
        alias="to", description="Where it ends, exclusive; at most 400 days after `from`"
    ),
    filters: WorkingFilters = None,
    search: WorkingSearch = None,
) -> Any:
    """A timeline view's bars and markers in one visible range, and its records with no end.

    A bar comes back when its span from start to end touches the range, a marker
    (a record with an end and no start) when its end falls in it, up to 500 together
    (`capped` says there were more). Records with no end are listed apart in
    `unscheduled`, up to 100, with `unscheduled_total` counting them all. Each record
    is read through its links with the caller's own access.
    """
    return await service.read_timeline(
        ctx, table_id, view_id, start=start, end=end, filters=filters, search=search
    )


@router.get(
    "/{table_id}/views/{view_id}/sprint",
    response_model=SprintRead,
    responses=_REFUSALS,
    dependencies=[PUBLIC],
)
async def read_sprint(
    table_id: UUID,
    view_id: UUID,
    service: TableViewSvc,
    ctx: Auth,
    on: date = Query(description="The day to read the sprint for, in the caller's calendar"),
    time_zone: str = Query(
        "UTC", max_length=64, description="The IANA time zone the sprint's days end in"
    ),
) -> Any:
    """Where a sprint board's sprint running on `on` stands.

    Its day of the sprint, its points or records done and in all, each person's share,
    the records not yet done, and a burndown with one point per day so far, worked out
    from the records' status history. `sprint` is `null` when none runs on the day;
    `next_sprint` is the first one starting after it. Up to 500 records are read.
    """
    return await service.read_sprint(ctx, table_id, view_id, on=on, time_zone=time_zone)


@router.post(
    "/{table_id}/views/{view_id}/sprint/complete",
    response_model=SprintCompleteResult,
    responses=_WRITE_REFUSALS,
    dependencies=[ASSISTANT, Depends(limit_table_write)],
)
async def complete_sprint(
    table_id: UUID, view_id: UUID, data: SprintComplete, service: TableViewSvc, ctx: Auth
) -> Any:
    """Move a sprint's unfinished records to the next sprint, or back to the backlog.

    Each record is written on its own against the revision the caller saw: one changed
    since stays where it is and comes back in `failed`, and the others still move.
    """
    return await service.complete_sprint(ctx, table_id, view_id, data)
