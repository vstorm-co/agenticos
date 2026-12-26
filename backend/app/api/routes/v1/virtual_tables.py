"""Virtual Tables routes - the HTTP face of the shared table service.

The console, agent tools, workflow nodes and the public API all reach the same
`VirtualTableService`; these routes add nothing to it but the wire format.

Routes acting on the collection carry a `require(...)` gate. Routes acting on one
table deliberately do not: the service resolves access against that table's owner,
visibility and grants, and a role-level gate would refuse a viewer who was
explicitly given edit on a single table - the case sharing exists for.

**The error envelope is part of the contract.** Every refusal answers
`{"error": {"code", "message", "details"}}` (`ErrorEnvelope`), and each `code` below
is stable: a client branches on it, not on the message.

- `REVISION_CONFLICT` (409): the record changed since it was read. `details` carries
  `current_revision`; read the record again and retry.
- `REVISION_REQUIRED` (428): an upsert found the record and was not told which
  revision it replaces. `details` carries `current_revision`.
- `SCHEMA_VERSION_CONFLICT` (409): the schema changed since it was read.
- `SCHEMA_DEPENDENCY` (409): something depends on what a schema change removes.
- `TABLE_ARCHIVED` (409): the table refuses writes.
- `BAD_REQUEST` (400): the table is not archived, so there is nothing to restore.
- `ALREADY_EXISTS` (409): a table name or a record's external id is taken.
- `VALIDATION_ERROR` (422): the request itself is malformed, refused before the service runs.
- `AUTHORIZATION_ERROR` (403): the caller lacks the permission a collection route requires.
- `CONCURRENT_CHANGE` (409): an upsert lost a race with a delete of the same record; retry.
- `INVALID_RECORD`, `ARCHIVED_COLUMN`, `INVALID_QUERY`, `INVALID_SCHEMA` (422): the
  value, filter or schema does not fit; `details.fields` names each field.
- `IDEMPOTENCY_KEY_REUSED` (422): the `Idempotency-Key` was used for a different
  request.
- `QUOTA_EXCEEDED` (402): the write would exceed a storage limit; `details` names the quota
  (`tables`, `records`, `record_bytes` or `storage_bytes`) and its ceiling.
- `RATE_LIMIT_EXCEEDED` (429): too many writes in the last minute; see `Retry-After`.
- `NOT_FOUND` (404): no such table or record - also what another organization's
  table, or one the caller may not reach, looks like.

**Idempotency.** Every record write accepts an `Idempotency-Key` header. Retrying a
write with the same key and the same body returns the stored answer (with
`Idempotent-Replayed: true`) and writes nothing; the same key with a different body
is refused. Keys are scoped to the caller and the kind of write. A replayed delete answers
204 as the first one did and is not marked.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime

from app.api.deps import (
    Auth,
    DurableTaskSvc,
    StreamingVirtualTableSvc,
    TableTemplateSvc,
    VirtualTableSvc,
    key_needs,
    limit_record_comment,
    limit_table_write,
    require,
)
from app.api.public_api import INTERNAL, PUBLIC
from app.api.routes.v1._path_convertors import ANYTEXT
from app.api.routes.v1._table_responses import answer
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.permissions import Perm
from app.schemas.agent import RunRequestRead
from app.schemas.presence import TableViewerList
from app.schemas.virtual_table import (
    MAX_PAGE_SEARCH,
    CellAccept,
    ErrorEnvelope,
    FillOutcome,
    FillRead,
    FillStart,
    FillStatus,
    ImportCreate,
    ImportRead,
    OperationKey,
    PageSearch,
    RecordBatchCreate,
    RecordBatchResult,
    RecordCommentAnswerList,
    RecordCommentCreate,
    RecordCommentList,
    RecordCommentUpdate,
    RecordCommentWrite,
    RecordCount,
    RecordCountQuery,
    RecordCreate,
    RecordDraftRequest,
    RecordExists,
    RecordExportQuery,
    RecordLinkedFrom,
    RecordList,
    RecordQuery,
    RecordRead,
    RecordRestore,
    RecordRevisionList,
    RecordSort,
    RecordSource,
    RecordUpdate,
    RecordUpsert,
    SchemaPreview,
    SchemaUpdate,
    SchemaVersionList,
    SortDirection,
    TableCreate,
    TableImageRead,
    TableImports,
    TableList,
    TableRead,
    TableScope,
    TableSort,
    TableTemplateList,
    TableUpdate,
)
from app.services.virtual_tables.imports import PART_BYTES
from app.services.virtual_tables.media import MAX_IMAGE_BYTES, media_url
from app.services.virtual_tables.templates import list_templates

router = APIRouter(dependencies=[PUBLIC])

IdempotencyKey = Annotated[
    OperationKey | None,
    Header(
        description=(
            "Makes a retry safe: the same key and body return the first answer, and the "
            "same key with a different body is refused."
        ),
    ),
]

# NUL is refused in every string that reaches a text column: PostgreSQL cannot store it.
_NO_NUL = r"^[^\x00]*$"
# An external id also refuses line breaks. Its route uses the `anytext` convertor, which
# matches them, so this is where an id holding one is refused rather than misrouted.
_PLAIN_KEY = r"^[^\x00\r\n]*$"

ExternalIdPath = Annotated[
    str,
    Path(
        min_length=1,
        max_length=255,
        pattern=_PLAIN_KEY,
        description="The caller's own key for the record. It may contain `/`.",
    ),
]

_REFUSALS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorEnvelope, "description": "No such table or record"},
    409: {"model": ErrorEnvelope, "description": "A conflict; see `error.code`"},
    422: {"model": ErrorEnvelope, "description": "The request does not fit the table"},
    428: {"model": ErrorEnvelope, "description": "`expected_revision` is required"},
}

# The collection routes carry a `require(...)` gate, which refuses with a 403 before the
# handler runs. The per-table routes have no gate and answer 404 for a table the caller may
# not reach, so they do not advertise it.
_QUOTA: dict[int | str, dict[str, Any]] = {
    402: {
        "model": ErrorEnvelope,
        "description": "`QUOTA_EXCEEDED`: the write would exceed a storage limit",
    },
}
_LIMITED: dict[int | str, dict[str, Any]] = {
    429: {
        "model": ErrorEnvelope,
        "description": "Too many table writes in the last minute; see `Retry-After`",
    },
}
# A write that stores something can also hit a quota. One that only removes or renames
# cannot, so it advertises the rate limit and not the quota.
_WRITE_REFUSALS: dict[int | str, dict[str, Any]] = {**_REFUSALS, **_LIMITED}
_TOO_LARGE: dict[int | str, dict[str, Any]] = {
    413: {"model": ErrorEnvelope, "description": "More records match than one export writes"},
}
_STORING_REFUSALS: dict[int | str, dict[str, Any]] = {**_WRITE_REFUSALS, **_QUOTA}
# Changing a task board itself is narrower than working on it: a caller who reaches the
# table, and so learns nothing from a refusal, may still not rename, reshape or archive it.
_BOARD_REFUSALS: dict[int | str, dict[str, Any]] = {
    **_WRITE_REFUSALS,
    403: {
        "model": ErrorEnvelope,
        "description": "A task board this caller may work on but not change",
    },
}

_GATED_REFUSALS: dict[int | str, dict[str, Any]] = {
    403: {
        "model": ErrorEnvelope,
        "description": "The caller lacks the permission this route requires",
    },
    **_REFUSALS,
}


@router.get(
    "",
    response_model=TableList,
    responses=_GATED_REFUSALS,
    dependencies=[Depends(require(Perm.TABLES_VIEW))],
)
async def list_tables(
    service: VirtualTableSvc,
    ctx: Auth,
    q: str | None = Query(
        None, max_length=100, pattern=_NO_NUL, description="Match on name or description"
    ),
    include_archived: bool = Query(False),
    sort: TableSort = Query(
        "name",
        description="`updated_at` orders by the table's own latest change, newest first; "
        "`last_change` also counts the latest write to one of its records. "
        "`home` puts your private task board first, followed by the same recent order.",
    ),
    scope: TableScope | None = Query(
        None,
        description="One tab of the Tables home: `mine`, `organization`, `agents`, "
        "`projects` or `shared`. `scopes` in the answer counts every tab either way",
    ),
    previews: bool = Query(
        False, description="Also return each table's first columns and newest records"
    ),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """The tables the caller may see, by name or by most recently changed."""
    return await service.list_tables(
        ctx,
        include_archived=include_archived,
        search=q,
        sort=sort,
        scope=scope,
        with_previews=previews,
        skip=skip,
        limit=limit,
    )


@router.post(
    "",
    response_model=TableRead,
    status_code=status.HTTP_201_CREATED,
    responses={**_GATED_REFUSALS, **_STORING_REFUSALS},
    dependencies=[Depends(require(Perm.TABLES_CREATE)), Depends(limit_table_write)],
)
async def create_table(
    data: TableCreate, service: VirtualTableSvc, templates: TableTemplateSvc, ctx: Auth
) -> Any:
    """Create a table with its first schema version, or start one from a template."""
    if data.template is not None:
        return await templates.create(ctx, data.template, data)
    return await service.create_table(ctx, data)


@router.get(
    "/templates",
    response_model=TableTemplateList,
    responses=_GATED_REFUSALS,
    dependencies=[Depends(require(Perm.TABLES_VIEW))],
)
async def list_table_templates() -> Any:
    """What each table template makes: its columns and its views, the default first."""
    return list_templates()


@router.get(
    "/pages",
    response_model=PageSearch,
    responses=_GATED_REFUSALS,
    dependencies=[Depends(require(Perm.TABLES_VIEW))],
)
async def search_table_pages(
    service: VirtualTableSvc,
    ctx: Auth,
    search: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SEARCH)] = 10,
) -> Any:
    """Records the caller may open whose title contains `search`, newest change first.

    A record is a page when its table has a document column; it is titled by the
    table's first text column. Only the caller's most recently changed tables are
    searched.
    """
    return await service.search_pages(ctx, search, limit=limit)


@router.get("/{table_id}", response_model=TableRead, responses=_REFUSALS)
async def describe_table(table_id: UUID, service: VirtualTableSvc, ctx: Auth) -> Any:
    """A table and the columns of its current schema."""
    return await service.describe_table(ctx, table_id)


@router.get(
    "/{table_id}/viewers",
    response_model=TableViewerList,
    responses=_REFUSALS,
    openapi_extra=INTERNAL,
)
async def read_table_viewers(table_id: UUID, service: VirtualTableSvc, ctx: Auth) -> Any:
    """Who has the table open in the console, and which record and cell they are on (#3902).

    Read like the table itself, by anybody who may read it, the caller included in
    the answer. Console only: a key would let a script log when each person works.
    """
    return await service.table_viewers(ctx, table_id)


@router.patch(
    "/{table_id}",
    response_model=TableRead,
    responses=_BOARD_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def update_table(
    table_id: UUID, data: TableUpdate, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """Rename a table or change its description."""
    return await service.update_table(ctx, table_id, data)


@router.post(
    "/{table_id}/archive",
    response_model=TableRead,
    responses=_BOARD_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def archive_table(
    table_id: UUID,
    service: VirtualTableSvc,
    ctx: Auth,
    unchanged_since: Annotated[
        AwareDatetime | None,
        Query(description="Archive only if nothing changed the table after this moment"),
    ] = None,
) -> Any:
    """Archive a table. Records stay readable; every write is refused."""
    return await service.archive_table(ctx, table_id, unchanged_since=unchanged_since)


@router.post(
    "/{table_id}/unarchive",
    response_model=TableRead,
    responses={
        400: {"model": ErrorEnvelope, "description": "`BAD_REQUEST`: the table is not archived"},
        **_BOARD_REFUSALS,
    },
    dependencies=[Depends(limit_table_write)],
)
async def unarchive_table(table_id: UUID, service: VirtualTableSvc, ctx: Auth) -> Any:
    """Restore an archived table, so it takes writes again.

    Needs the same edit right as archiving. Refused with `BAD_REQUEST` (400) when the
    table is not archived, and with `ALREADY_EXISTS` (409) when a live table has
    taken its name since; rename that one first.
    """
    return await service.unarchive_table(ctx, table_id)


@router.put(
    "/{table_id}/schema",
    response_model=TableRead,
    responses=_BOARD_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def change_schema(
    table_id: UUID, data: SchemaUpdate, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """Append the next schema version from the full list of columns the table should have.

    A column whose type changes rewrites the values it holds. One holding values that
    do not read as the new type is refused unless it is in `clear_unconvertible`, which
    empties those cells, each record keeping its old value in history.
    """
    return await service.update_schema(ctx, table_id, data)


@router.post(
    "/{table_id}/schema/preview",
    response_model=SchemaPreview,
    responses=_BOARD_REFUSALS,
    # It reads every value of each column it retypes, as the change does.
    dependencies=[Depends(limit_table_write)],
)
async def preview_schema(
    table_id: UUID, data: SchemaUpdate, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """What `PUT /schema` with the same body would do to each column changing type.

    Counts the values that stay, are rewritten and do not convert, with a few
    examples, and writes nothing. Needs the same edit right as the change itself, and
    counts against the same write allowance.
    """
    return await service.preview_schema(ctx, table_id, data)


@router.post(
    "/{table_id}/columns/{column_id}/fill",
    response_model=FillOutcome,
    responses=_WRITE_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def start_fill(
    table_id: UUID, column_id: UUID, data: FillStart, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """Estimate filling an agent column's cells and, unless `dry_run`, start it.

    The cells are the empty ones, or with `refill` every one - a person's edits
    included - oldest record first, at most 500. A fill already running takes them
    on its queue. The fill runs as the member who set the column's fill up, with their
    access to the table and the agent's own tools and budget. The estimate comes
    from the column's earlier fills, or the agent's recent runs, and says which.
    """
    return await service.start_fill(ctx, table_id, column_id, data)


@router.post(
    "/{table_id}/columns/{column_id}/fill/stop",
    response_model=FillRead,
    responses=_WRITE_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def stop_fill(table_id: UUID, column_id: UUID, service: VirtualTableSvc, ctx: Auth) -> Any:
    """Stop the column's running fill. The cells it already wrote stay; the rest stay empty."""
    return await service.stop_fill(ctx, table_id, column_id)


@router.get(
    "/{table_id}/columns/{column_id}/fill/review",
    response_model=RecordList,
    responses=_REFUSALS,
)
async def cells_to_review(
    table_id: UUID,
    column_id: UUID,
    service: VirtualTableSvc,
    ctx: Auth,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Any:
    """The records whose cell of an agent column waits on a person.

    Answers the agent was unsure of come first, then cells it could not fill, each
    record with the cell's fill meta: its note and sources. Editing the cell, or
    accepting it, takes it off the list.
    """
    return await service.cells_to_review(ctx, table_id, column_id, skip=skip, limit=limit)


@router.post(
    "/{table_id}/columns/{column_id}/fill/review/{record_id}/accept",
    response_model=RecordRead,
    responses=_WRITE_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def accept_cell(
    table_id: UUID,
    column_id: UUID,
    record_id: UUID,
    data: CellAccept,
    service: VirtualTableSvc,
    ctx: Auth,
) -> Any:
    """Keep an answer the agent was unsure of as it is; its value and revision stay.

    `revision` and `run_id` are the record's revision and the answer's run when it was
    read: if a fill answered again since, the request is refused with 409 rather than
    keeping an answer unseen.
    """
    return await service.accept_cell(
        ctx, table_id, column_id, record_id, revision=data.revision, run_id=data.run_id
    )


@router.get("/{table_id}/columns/{column_id}/fill", response_model=FillStatus, responses=_REFUSALS)
async def fill_status(table_id: UUID, column_id: UUID, service: VirtualTableSvc, ctx: Auth) -> Any:
    """The column's latest fill: how many cells are done, for review or failed, and its cost."""
    return await service.fill_status(ctx, table_id, column_id)


_NOT_ACCEPTABLE: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorEnvelope, "description": "The file or a part of it is not acceptable"},
}
_IMPORT_REFUSALS: dict[int | str, dict[str, Any]] = {**_STORING_REFUSALS, **_NOT_ACCEPTABLE}
# A part is not metered as a write: it stores no record, and the declared size bounds them.
_PART_REFUSALS: dict[int | str, dict[str, Any]] = {**_REFUSALS, **_NOT_ACCEPTABLE}


@router.get("/{table_id}/imports", response_model=TableImports, responses=_REFUSALS)
async def list_imports(table_id: UUID, service: VirtualTableSvc, ctx: Auth) -> Any:
    """The table's latest background imports, and how many more records it holds."""
    return await service.list_imports(ctx, table_id)


@router.post(
    "/{table_id}/imports",
    status_code=201,
    response_model=ImportRead,
    responses=_IMPORT_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def start_import(
    table_id: UUID, data: ImportCreate, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """Import a CSV file in the background: say its size and where its columns go, then
    send it with `PUT .../parts/{index}`.

    The import runs once its last part arrives, as the caller, whose access bounds every
    row it writes; the first row is the file's header. A table imports one file at a time.
    """
    return await service.start_import(ctx, table_id, data)


@router.get("/{table_id}/imports/{import_id}", response_model=ImportRead, responses=_REFUSALS)
async def get_import(table_id: UUID, import_id: UUID, service: VirtualTableSvc, ctx: Auth) -> Any:
    """How far an import got: the bytes uploaded and read, the rows written and refused."""
    return await service.get_import(ctx, table_id, import_id)


# routes-helper: bound the raw part read before handing its bytes to the service.
async def _part(request: Request, limit: int) -> bytes:
    """The request's body, refused once it is longer than `limit`."""
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise BadRequestError(
                message="A part is longer than a part may be", details={"max_bytes": limit}
            )
        body.extend(chunk)
    return bytes(body)


@router.put(
    "/{table_id}/imports/{import_id}/parts/{index}",
    response_model=ImportRead,
    responses=_PART_REFUSALS,
    dependencies=[Depends(limit_table_write)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def upload_import_part(
    table_id: UUID,
    import_id: UUID,
    index: Annotated[int, Path(ge=0)],
    request: Request,
    service: VirtualTableSvc,
    ctx: Auth,
) -> Any:
    """Send the file's part `index`, the bytes from `index` times `part_bytes`.

    Every part but the last is exactly `part_bytes` long, and they go in order. A part
    sent again is answered with the import as it stands. The last one starts the import.
    """

    # Read only once the service has found the import the caller may upload to and
    # how long this part is: never more than that, and nothing for a stranger.
    async def read(limit: int) -> bytes:
        return await _part(request, min(limit, PART_BYTES))

    return await service.upload_import_part(ctx, table_id, import_id, index, read)


@router.post(
    "/{table_id}/imports/{import_id}/stop",
    response_model=ImportRead,
    responses=_WRITE_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def stop_import(table_id: UUID, import_id: UUID, service: VirtualTableSvc, ctx: Auth) -> Any:
    """Stop an import. The rows it wrote stay; the rest of the file is not read."""
    return await service.stop_import(ctx, table_id, import_id)


@router.get("/{table_id}/schema-versions", response_model=SchemaVersionList, responses=_REFUSALS)
async def list_schema_versions(
    table_id: UUID,
    service: VirtualTableSvc,
    ctx: Auth,
    version: int | None = Query(None, ge=1, description="Return only this schema version"),
) -> Any:
    """Schema history, optionally restricted to one version without loading the rest."""
    return await service.list_schema_versions(ctx, table_id, version=version)


@router.get("/{table_id}/records", response_model=RecordList, responses=_REFUSALS)
async def list_records(
    table_id: UUID,
    service: VirtualTableSvc,
    ctx: Auth,
    sort: str = Query("created_at", description="`created_at`, `updated_at` or a column id"),
    direction: SortDirection = Query("asc"),
    skip: int = Query(0, ge=0, le=10_000),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """A page of records, unfiltered. Use `POST .../records/query` to filter."""
    query = RecordQuery(sort=RecordSort(by=sort, direction=direction), skip=skip, limit=limit)
    return await service.list_records(ctx, table_id, query)


@router.post("/{table_id}/records/query", response_model=RecordList, responses=_REFUSALS)
async def query_records(
    table_id: UUID, query: RecordQuery, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """A page of records matching typed filters, in a deterministic order."""
    return await service.list_records(ctx, table_id, query)


@router.post("/{table_id}/records/count", response_model=RecordCount, responses=_REFUSALS)
async def count_records(
    table_id: UUID, query: RecordCountQuery, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """How many records match typed filters and a search, counted up to 100,000.

    A listing has no `total`; this is the separate, bounded question. `capped`
    says more match than were counted.
    """
    return await service.count_records(ctx, table_id, query)


@router.get("/{table_id}/records/exists", response_model=RecordExists, responses=_REFUSALS)
async def record_exists(
    table_id: UUID,
    service: VirtualTableSvc,
    ctx: Auth,
    external_id: str = Query(..., min_length=1, max_length=255, pattern=_PLAIN_KEY),
) -> Any:
    """Whether a record with this external id exists."""
    return RecordExists(exists=await service.record_exists(ctx, table_id, external_id))


@router.get(
    f"/{{table_id}}/records/by-external-id/{{external_id:{ANYTEXT}}}",
    response_model=RecordRead,
    responses=_REFUSALS,
)
async def get_record_by_external_id(
    table_id: UUID, external_id: ExternalIdPath, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """One record, by the caller's own key for it."""
    return await service.get_record_by_external_id(ctx, table_id, external_id)


@router.put(
    f"/{{table_id}}/records/by-external-id/{{external_id:{ANYTEXT}}}",
    response_model=RecordRead,
    responses={**_STORING_REFUSALS, 201: {"model": RecordRead, "description": "Created"}},
    dependencies=[Depends(limit_table_write)],
)
async def upsert_record(
    table_id: UUID,
    external_id: ExternalIdPath,
    data: RecordUpsert,
    response: Response,
    service: VirtualTableSvc,
    ctx: Auth,
    idempotency_key: IdempotencyKey = None,
) -> Any:
    """Create the record with this external id, or update it.

    201 when it was created. When it already exists the call is an update: send
    `expected_revision`, or receive `REVISION_REQUIRED` (428) with the revision to send.
    """
    written = await service.upsert_record(
        ctx, table_id, external_id, data, operation_key=idempotency_key
    )
    return answer(response, written)


@router.post(
    "/{table_id}/records",
    response_model=RecordRead,
    status_code=status.HTTP_201_CREATED,
    responses=_STORING_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def create_record(
    table_id: UUID,
    data: RecordCreate,
    response: Response,
    service: VirtualTableSvc,
    ctx: Auth,
    idempotency_key: IdempotencyKey = None,
) -> Any:
    """Create a record at revision 1."""
    written = await service.create_record(ctx, table_id, data, operation_key=idempotency_key)
    return answer(response, written)


@router.post(
    "/{table_id}/records/batch",
    response_model=RecordBatchResult,
    responses=_WRITE_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def create_records(
    table_id: UUID,
    data: RecordBatchCreate,
    response: Response,
    service: VirtualTableSvc,
    ctx: Auth,
    idempotency_key: IdempotencyKey = None,
) -> Any:
    """Create up to 200 records, each on its own - what a CSV import sends.

    A record that is refused is listed in `failed` with the code a single create
    would answer (`INVALID_RECORD`, `ALREADY_EXISTS`, `QUOTA_EXCEEDED`...), and the
    others are written. A row repeating an external id the batch already named is
    `INVALID_RECORD`. With `update_existing`, a record changed after `as_of` is left
    as it is and listed as `REVISION_CONFLICT`; the first batch of an import omits
    `as_of` and sends the one it is answered with on the rest. The whole batch counts
    once against the write rate limit, and with an `Idempotency-Key` a batch sent
    again answers what it did the first time.
    """
    result, replayed = await service.write_batch(ctx, table_id, data, operation_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result


@router.post(
    "/{table_id}/records/export",
    responses={
        **_REFUSALS,
        **_TOO_LARGE,
        429: {
            "model": ErrorEnvelope,
            "description": "An export is running or its rate limit is spent; see Retry-After",
        },
    },
)
async def export_records(
    table_id: UUID, query: RecordExportQuery, service: StreamingVirtualTableSvc, ctx: Auth
) -> Any:
    """The records a query matches, in its order, as a CSV file headed by column labels.

    A select cell is written as its option's label, several as `a; b`, a yes/no as
    `true` or `false`, and an empty cell as nothing. A text cell a spreadsheet would
    read as a formula is written with a leading `'`. More than 100,000 matching
    records are refused with `EXPORT_TOO_LARGE` (413): narrow them with a filter.
    Reads are bounded by decoded JSON bytes. One export per organization may
    stream at once, with ten starts per minute; other starts receive 429 and Retry-After.
    """
    export = await service.export_records(ctx, table_id, query)
    return StreamingResponse(
        export.lines,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{export.filename}"'},
    )


@router.get("/{table_id}/records/{record_id}", response_model=RecordRead, responses=_REFUSALS)
async def get_record(table_id: UUID, record_id: UUID, service: VirtualTableSvc, ctx: Auth) -> Any:
    """One record."""
    return await service.get_record(ctx, table_id, record_id)


@router.patch(
    "/{table_id}/records/{record_id}",
    response_model=RecordRead,
    responses=_STORING_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def update_record(
    table_id: UUID,
    record_id: UUID,
    data: RecordUpdate,
    response: Response,
    service: VirtualTableSvc,
    ctx: Auth,
    idempotency_key: IdempotencyKey = None,
) -> Any:
    """Change the named cells, if the record is still at `expected_revision`.

    An update that would leave every cell as it is changes nothing: the revision stays and
    the current record is returned.
    """
    written = await service.update_record(
        ctx, table_id, record_id, data, operation_key=idempotency_key
    )
    return answer(response, written)


@router.get(
    "/{table_id}/records/{record_id}/revisions",
    response_model=RecordRevisionList,
    responses=_REFUSALS,
)
async def list_record_revisions(
    table_id: UUID,
    record_id: UUID,
    service: VirtualTableSvc,
    ctx: Auth,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """A record's changes, newest first, each with who or what made it.

    History older than the deployment's retention window is gone, so the oldest
    change listed may not be the record's creation.
    """
    return await service.list_revisions(ctx, table_id, record_id, skip=skip, limit=limit)


@router.post(
    "/{table_id}/records/{record_id}/revisions/{revision}/restore",
    response_model=RecordRead,
    responses=_STORING_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def restore_record_revision(
    table_id: UUID,
    record_id: UUID,
    data: RecordRestore,
    response: Response,
    service: VirtualTableSvc,
    ctx: Auth,
    revision: int = Path(ge=1),
) -> Any:
    """Put the record's cells back as they were at `revision`, as a new revision.

    An ordinary update in the caller's name: it needs edit access and the revision the
    caller read. Computed and archived columns keep what they hold now. Refused with
    `BAD_REQUEST` when the history no longer holds every change since that revision.
    """
    written = await service.restore_revision(ctx, table_id, record_id, revision, data)
    return answer(response, written)


@router.get(
    "/{table_id}/records/{record_id}/linked-from",
    response_model=RecordLinkedFrom,
    responses=_REFUSALS,
)
async def record_linked_from(
    table_id: UUID, record_id: UUID, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """What points at a record: up to 50 records that link to it, and the projects holding its table.

    Only records of tables the caller can view and projects they can open are listed.
    """
    return await service.linked_from(ctx, table_id, record_id)


_COMMENT_REFUSALS: dict[int | str, dict[str, Any]] = {
    **_WRITE_REFUSALS,
    403: {
        "model": ErrorEnvelope,
        "description": "Only the comment's author, or someone who may edit the table, may",
    },
}


@router.get(
    "/{table_id}/records/{record_id}/comments",
    response_model=RecordCommentList,
    responses=_REFUSALS,
)
async def list_record_comments(
    table_id: UUID,
    record_id: UUID,
    service: VirtualTableSvc,
    ctx: Auth,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
) -> Any:
    """A record's comments, oldest first; a reply names its thread's first comment."""
    return await service.list_comments(ctx, table_id, record_id, skip=skip, limit=limit)


_DRAFT_REFUSALS: dict[int | str, dict[str, Any]] = {
    **_WRITE_REFUSALS,
    403: {
        "model": ErrorEnvelope,
        "description": "The caller may not edit the table, or may not run the agent",
    },
}


@router.post(
    "/{table_id}/records/{record_id}/drafts",
    response_model=RunRequestRead,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_DRAFT_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def ask_for_record_draft(
    table_id: UUID,
    record_id: UUID,
    data: RecordDraftRequest,
    service: VirtualTableSvc,
    ctx: Auth,
    response: Response,
) -> Any:
    """Ask an agent to write into the record's document, as the caller. Saves nothing.

    The run is queued like `POST /agents/{agent_id}/run` with `Prefer: respond-async`,
    in the caller's name and against their budget, with the record given to the agent
    as data. Poll `Location` (`GET /api/v1/run-requests/{id}`) for the suggestion;
    accepting it is an ordinary record update carrying `drafted_by_run_id`.
    """
    queued = await service.ask_for_draft(ctx, table_id, record_id, data)
    response.headers["Location"] = f"{settings.API_V1_STR}/run-requests/{queued.id}"
    return queued


_ASKING_REFUSALS: dict[int | str, dict[str, Any]] = {
    **_WRITE_REFUSALS,
    403: {
        "model": ErrorEnvelope,
        "description": "The comment asks an agent the caller may read but not run",
    },
}


@router.post(
    "/{table_id}/records/{record_id}/comments",
    response_model=RecordCommentWrite,
    status_code=status.HTTP_201_CREATED,
    responses=_ASKING_REFUSALS,
    dependencies=[Depends(limit_table_write), Depends(limit_record_comment)],
)
async def create_record_comment(
    table_id: UUID,
    record_id: UUID,
    data: RecordCommentCreate,
    service: VirtualTableSvc,
    ctx: Auth,
) -> Any:
    """Comment on a record, or answer a thread. Needs only view access to the table.

    Each member in `mentions` who can open the table is told; the rest are named in
    `unreached`, and the comment gives them no access.

    With `ask_agent_id` the comment also asks that agent, run as the caller with the
    record and the thread as data: `asked` is the run request to poll. Its answer is
    not posted by itself: the caller reads it and posts it in the thread as the agent
    (`POST .../comments/answers/{request_id}`) or dismisses it, since the agent read
    what anyone who may comment wrote, with the caller's authority.
    """
    return await service.create_comment(ctx, table_id, record_id, data)


_ANSWER_REFUSALS: dict[int | str, dict[str, Any]] = {
    **_WRITE_REFUSALS,
    400: {"model": ErrorEnvelope, "description": "The run has not completed with an answer"},
    409: {"model": ErrorEnvelope, "description": "The answer was already posted or dismissed"},
}


@router.get(
    "/{table_id}/records/{record_id}/comments/answers",
    response_model=RecordCommentAnswerList,
    responses=_REFUSALS,
    dependencies=[Depends(key_needs(Perm.AGENTS_RUN))],
)
async def list_record_comment_answers(
    table_id: UUID, record_id: UUID, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """The agents the caller asked in the record's comments whose answers wait for them.

    Newest first, at most 20, each with its run request as `GET /run-requests/{id}`
    reads it: still running, failed, or completed with the answer to post. A key
    needs `agents:run`, as `GET /run-requests/{id}` does: an answer not yet posted
    holds what the agent read with the caller's whole authority.
    """
    return await service.comment_answers(ctx, table_id, record_id)


@router.post(
    "/{table_id}/records/{record_id}/comments/answers/{request_id}",
    response_model=RecordCommentWrite,
    status_code=status.HTTP_201_CREATED,
    responses=_ANSWER_REFUSALS,
    dependencies=[Depends(key_needs(Perm.AGENTS_RUN)), Depends(limit_table_write)],
)
async def post_record_comment_answer(
    table_id: UUID, record_id: UUID, request_id: UUID, service: VirtualTableSvc, ctx: Auth
) -> Any:
    """Post an answer the caller asked for in its thread, as the agent, exactly as it ran."""
    return await service.post_answer(ctx, table_id, record_id, request_id)


@router.delete(
    "/{table_id}/records/{record_id}/comments/answers/{request_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=_ANSWER_REFUSALS,
    dependencies=[Depends(key_needs(Perm.AGENTS_RUN)), Depends(limit_table_write)],
)
async def dismiss_record_comment_answer(
    table_id: UUID, record_id: UUID, request_id: UUID, service: VirtualTableSvc, ctx: Auth
) -> None:
    """Set aside an answer the caller asked for, without posting it."""
    await service.dismiss_answer(ctx, table_id, record_id, request_id)


@router.patch(
    "/{table_id}/records/{record_id}/comments/{comment_id}",
    response_model=RecordCommentWrite,
    responses=_COMMENT_REFUSALS,
    dependencies=[Depends(limit_table_write), Depends(limit_record_comment)],
)
async def update_record_comment(
    table_id: UUID,
    record_id: UUID,
    comment_id: UUID,
    data: RecordCommentUpdate,
    service: VirtualTableSvc,
    ctx: Auth,
) -> Any:
    """Change the caller's own comment. One an agent or a key wrote stays as written."""
    return await service.update_comment(ctx, table_id, record_id, comment_id, data)


@router.delete(
    "/{table_id}/records/{record_id}/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=_COMMENT_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def delete_record_comment(
    table_id: UUID, record_id: UUID, comment_id: UUID, service: VirtualTableSvc, ctx: Auth
) -> None:
    """Delete a comment, and a thread's replies with its first one.

    Its author, or someone who may edit the table, may.
    """
    await service.delete_comment(ctx, table_id, record_id, comment_id)


@router.delete(
    "/{table_id}/records/{record_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=_WRITE_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def delete_record(
    table_id: UUID,
    record_id: UUID,
    service: VirtualTableSvc,
    ctx: Auth,
    expected_revision: int = Query(..., ge=1, description="The revision the caller last read"),
    idempotency_key: IdempotencyKey = None,
) -> None:
    """Delete a record, if it is still at `expected_revision`. Its history is kept."""
    await service.delete_record(
        ctx,
        table_id,
        record_id,
        expected_revision=expected_revision,
        operation_key=idempotency_key,
    )


@router.post(
    "/{table_id}/media",
    status_code=201,
    response_model=TableImageRead,
    responses={
        **_STORING_REFUSALS,
        400: {"model": ErrorEnvelope, "description": "Unsupported or oversized image"},
    },
    dependencies=[Depends(limit_table_write)],
)
async def upload_table_image(
    table_id: UUID, file: UploadFile, ctx: Auth, service: VirtualTableSvc
) -> Any:
    """Paste a raster image (at most 100 MiB), visible only to table readers."""
    try:
        data = await file.read(MAX_IMAGE_BYTES + 1)
    finally:
        await file.close()
    media = await service.upload_image(ctx, table_id, data)
    return TableImageRead(
        id=media.id,
        url=media_url(organization_id=ctx.organization_id, table_id=table_id, media_id=media.id),
    )


@router.get("/{table_id}/media/{media_id}", response_model=None, responses=_REFUSALS)
async def read_table_image(
    table_id: UUID, media_id: UUID, ctx: Auth, service: VirtualTableSvc
) -> Any:
    """Read an image under the table's current grants; never cache private bytes."""
    media = await service.read_image(ctx, table_id, media_id)
    return Response(
        content=media.data,
        media_type=media.mime_type,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete(
    "/{table_id}/media/{media_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_WRITE_REFUSALS,
    dependencies=[Depends(limit_table_write)],
)
async def discard_table_image(
    table_id: UUID, media_id: UUID, ctx: Auth, service: VirtualTableSvc
) -> Any:
    """Discard an abandoned upload; images in records or their history are retained."""
    await service.discard_image(ctx, table_id, media_id)


@router.get("/{table_id}/assignee-options", response_model=list[RecordSource] | None)
async def assignee_options(table_id: UUID, ctx: Auth, service: DurableTaskSvc) -> Any:
    """Eligible task reviewers; null for an ordinary table's unrestricted people columns."""
    return await service.assignee_options(ctx, table_id)
