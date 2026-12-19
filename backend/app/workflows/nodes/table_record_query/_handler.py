"""`table.record.query`: one page of a table's records, filtered and sorted.

A page, never the whole table: at most 100 records, with `has_more` saying
whether more match. A workflow that needs to walk more pages asks again with a
later `skip`; silently reading every record of a large table is not something a
step does on its own.
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.schemas.virtual_table import RecordFilter, RecordQuery, RecordSort, TableRead
from app.services.virtual_tables.exceptions import InvalidQueryError
from app.services.virtual_tables.facade import VirtualTableService
from app.services.virtual_tables.presentation import filters_by_label
from app.services.virtual_tables.records import check_query
from app.workflows.contracts.io import TableIORef
from app.workflows.contracts.results import Completed, NodeResult
from app.workflows.nodes._tables import (
    RECORD_FILTERS_FIELD,
    TABLE_FIELD,
    TableRecordOutput,
    check_table,
    not_configured,
    record_output,
    with_service,
)


class TableRecordQueryConfig(BaseModel):
    """Which records, in what order, and how many."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    table: TableIORef = TABLE_FIELD
    filters: list[RecordFilter] = RECORD_FILTERS_FIELD
    sort: RecordSort = Field(default_factory=RecordSort)
    limit: int = Field(default=50, ge=1, le=100)
    skip: int = Field(default=0, ge=0, le=10_000, json_schema_extra={"x-bindable": True})


class TableRecordPage(BaseModel):
    """A page of records, and whether more match."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    records: tuple[TableRecordOutput, ...]
    has_more: bool


def _resolved_sort(table: TableRead, sort: RecordSort) -> RecordSort:
    """Prefer stable ids and record timestamps to a live column's label."""
    key = sort.by.strip() or "created_at"
    if key not in {"created_at", "updated_at"}:
        try:
            key = str(UUID(key))
        except ValueError:
            matches = [
                column.id
                for column in table.columns
                if not column.archived and column.label.casefold() == key.casefold()
            ]
            if len(matches) != 1:
                raise InvalidQueryError(
                    "sort.by", "Choose one live column by label or id"
                ) from None
            key = str(matches[0])
    resolved = sort.model_copy(update={"by": key})
    check_query([column for column in table.columns if not column.archived], [], resolved)
    return resolved


async def check_resources(
    db: AsyncSession, ctx: AuthContext, config: BaseModel
) -> list[tuple[str, str]]:
    if not isinstance(config, TableRecordQueryConfig):
        return []
    problems = await check_table(db, ctx, config.table, writes=False)
    if problems or config.sort.by.strip() in {"", "created_at", "updated_at"}:
        return problems
    table = await VirtualTableService(db).describe_table(ctx, config.table.table_id)
    try:
        _resolved_sort(table, config.sort)
    except InvalidQueryError as exc:
        return [("sort.by", exc.message)]
    return []


async def handle(config: BaseModel | None, node_input: BaseModel | None) -> NodeResult:
    """Read one page."""
    if not isinstance(config, TableRecordQueryConfig):
        return not_configured("This step has no table")

    async def work(service: VirtualTableService, auth: AuthContext) -> NodeResult:
        table = await service.describe_table(auth, config.table.table_id)
        page = await service.list_records(
            auth,
            table.id,
            RecordQuery(
                filters=filters_by_label(table.columns, config.filters),
                sort=_resolved_sort(table, config.sort),
                skip=config.skip,
                limit=config.limit,
            ),
        )
        return Completed[TableRecordPage](
            output=TableRecordPage(
                records=tuple(record_output(table, record) for record in page.items),
                has_more=page.has_more,
            )
        )

    return await with_service(work)
