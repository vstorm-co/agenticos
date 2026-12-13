"""Virtual Tables repository (PostgreSQL async).

Pure data access. Every function that touches a table or its records takes the
`organization_id` and filters on it, so a table id from another tenant finds
nothing here rather than relying on a caller to check afterwards.

Records live in one JSONB document keyed by column id, so a typed comparison
reads the cell as text and casts it (:func:`_typed`). The service has already
validated every stored value against its column's type, which is what makes the
cast safe; nothing here re-checks it.

Two writes are built on `INSERT ... ON CONFLICT DO NOTHING ... RETURNING` rather
than "read, then insert", because that is what makes them race-free:
:func:`insert_record` (a second insert of one external id returns nothing instead
of a duplicate) and :func:`claim_receipt` (a retried operation key claims the same
row). A caller that loses the race gets `None` and reads the winner.
"""

from collections.abc import AsyncGenerator, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any, NamedTuple
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    ColumnElement,
    Date,
    DateTime,
    Numeric,
    Text,
    and_,
    any_,
    case,
    cast,
    delete,
    false,
    func,
    literal,
    literal_column,
    or_,
    select,
    text,
    true,
    tuple_,
    union_all,
    update,
)
from sqlalchemy import column as sa_column
from sqlalchemy import values as sa_values
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, array
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.resource_icons import ResourceIconName
from app.db.models.record_comment import RecordComment
from app.db.models.resource_grant import Visibility
from app.db.models.task_board import TaskBoard
from app.db.models.virtual_table import (
    VirtualTable,
    VirtualTableCounter,
    VirtualTableMedia,
    VirtualTableOutbox,
    VirtualTableReceipt,
    VirtualTableRecord,
    VirtualTableRecordHistory,
    VirtualTableSchemaVersion,
)
from app.repositories._search import contains_ci
from app.schemas.virtual_table import CellValue, FilterOp, FilterValue, SortDirection, TableSort


async def storage_bytes(db: AsyncSession, *, organization_id: UUID) -> int:
    """Stored payload bytes, including retained copies and record comments, for one tenant.

    pg_column_size reads TOAST sizes without decompressing the complete values.
    Callers serialize checks and writes with the organization's storage lock.
    """
    totals = union_all(
        select(
            func.coalesce(func.sum(func.octet_length(VirtualTableMedia.data)), 0).label("bytes")
        ).where(VirtualTableMedia.organization_id == organization_id),
        select(
            func.coalesce(
                func.sum(
                    func.pg_column_size(VirtualTableRecord.values)
                    + func.coalesce(func.pg_column_size(VirtualTableRecord.cell_meta), 0)
                ),
                0,
            ).label("bytes")
        ).where(VirtualTableRecord.organization_id == organization_id),
        select(
            func.coalesce(
                func.sum(
                    func.coalesce(func.pg_column_size(VirtualTableRecordHistory.before), 0)
                    + func.coalesce(func.pg_column_size(VirtualTableRecordHistory.after), 0)
                ),
                0,
            ).label("bytes")
        ).where(VirtualTableRecordHistory.organization_id == organization_id),
        select(
            func.coalesce(func.sum(func.pg_column_size(VirtualTableReceipt.outcome)), 0).label(
                "bytes"
            )
        ).where(VirtualTableReceipt.organization_id == organization_id),
        select(
            func.coalesce(func.sum(func.pg_column_size(VirtualTableOutbox.payload)), 0).label(
                "bytes"
            )
        ).where(VirtualTableOutbox.organization_id == organization_id),
        select(
            func.coalesce(
                func.sum(
                    func.octet_length(RecordComment.body)
                    + func.pg_column_size(RecordComment.mentions)
                    + func.pg_column_size(RecordComment.source)
                ),
                0,
            ).label("bytes")
        ).where(RecordComment.organization_id == organization_id),
    ).subquery()
    held = await db.scalar(select(func.sum(totals.c.bytes)))
    return int(held or 0)


class SqlKind(StrEnum):
    """How a cell is read out of the JSONB document to compare or sort it."""

    TEXT = "text"
    NUMERIC = "numeric"
    INTEGER = "integer"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"
    ARRAY = "array"


@dataclass(frozen=True)
class FilterClause:
    """One validated condition on one column."""

    column_id: UUID
    kind: SqlKind
    op: FilterOp
    value: FilterValue


@dataclass(frozen=True)
class SearchClause:
    """Text a record must contain somewhere a person would read it.

    `text_columns` are the live text and long text columns, searched for `term`
    itself. A select cell holds option ids, not what anyone typed, so it is
    searched through `options`: for each live select column, the ids of the
    options whose label contains the term, and whether the column holds many.
    """

    term: str
    text_columns: tuple[UUID, ...]
    options: tuple[tuple[UUID, bool, tuple[str, ...]], ...]


@dataclass(frozen=True)
class SortClause:
    """What a listing is ordered by, ahead of the record id that always breaks ties.

    `column_id` is set for a column and `None` for a record timestamp, in which
    case `field` names which one.
    """

    direction: SortDirection
    column_id: UUID | None = None
    kind: SqlKind = SqlKind.TEXT
    field: str = "created_at"


# -- tables ------------------------------------------------------------------


async def tables_linking_to(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID
) -> list[tuple[VirtualTable, list[dict[str, Any]]]]:
    """Each table whose current schema has a link column to `table_id`, with its columns."""
    rows = await db.execute(
        select(VirtualTable, VirtualTableSchemaVersion.columns)
        .join(
            VirtualTableSchemaVersion,
            and_(
                VirtualTableSchemaVersion.table_id == VirtualTable.id,
                VirtualTableSchemaVersion.version == VirtualTable.schema_version,
            ),
        )
        .where(
            VirtualTable.organization_id == organization_id,
            VirtualTableSchemaVersion.columns.contains(
                [{"type": "link", "link_table_id": str(table_id)}]
            ),
        )
        .order_by(VirtualTable.name, VirtualTable.id)
    )
    return [(table, columns) for table, columns in rows.tuples().all()]


async def records_linking(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    column_ids: Sequence[UUID],
    record_id: UUID,
    limit: int,
) -> list[VirtualTableRecord]:
    """Records of `table_id` whose cell in any of `column_ids` names `record_id`, newest first."""
    named = [str(record_id)]
    return list(
        (
            await db.scalars(
                select(VirtualTableRecord)
                .where(
                    VirtualTableRecord.organization_id == organization_id,
                    VirtualTableRecord.table_id == table_id,
                    or_(
                        *(
                            VirtualTableRecord.values[str(column_id)].contains(named)
                            for column_id in column_ids
                        )
                    ),
                )
                .order_by(VirtualTableRecord.created_at.desc(), VirtualTableRecord.id)
                .limit(limit)
            )
        ).all()
    )


async def get_tables_by_ids(
    db: AsyncSession, table_ids: Sequence[UUID], *, organization_id: UUID
) -> list[VirtualTable]:
    """The organization's tables among `table_ids`; another organization's are left out."""
    if not table_ids:
        return []
    rows = await db.scalars(
        select(VirtualTable).where(
            VirtualTable.id.in_(table_ids), VirtualTable.organization_id == organization_id
        )
    )
    return list(rows.all())


async def get_table(
    db: AsyncSession,
    table_id: UUID,
    *,
    organization_id: UUID,
    for_update: bool = False,
    for_share: bool = False,
) -> VirtualTable | None:
    """One table in one organization.

    `for_update` serializes schema changes and archiving. `for_share` is what a record
    write takes: any number of writers hold it together, and it conflicts with
    `for_update`, so a write and a schema change or archive of the same table never
    interleave. Both re-read the row once they get the lock, so a waiter sees the
    committed schema version and archive state rather than the ones it started with.
    """
    query = select(VirtualTable).where(
        VirtualTable.id == table_id, VirtualTable.organization_id == organization_id
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    elif for_share:
        query = query.with_for_update(read=True).execution_options(populate_existing=True)
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def get_live_table_by_name(
    db: AsyncSession, name: str, *, organization_id: UUID
) -> VirtualTable | None:
    result = await db.execute(
        select(VirtualTable).where(
            VirtualTable.name == name,
            VirtualTable.organization_id == organization_id,
            VirtualTable.archived_at.is_(None),
        )
    )
    return result.scalar_one_or_none()


def visible_tables_where(
    *,
    organization_id: UUID,
    user_id: UUID,
    see_all: bool,
    shared_ids: list[UUID],
    managed_ids: list[UUID] | None = None,
    excluded_ids: list[UUID] | None = None,
    record_ids: Collection[UUID] | None = None,
    include_archived: bool = False,
    search: str | None = None,
) -> list[ColumnElement[bool]]:
    """The predicates that admit the tables one member may see.

    `see_all` is true when the caller's role reaches the whole organization; the
    ownership predicate is then skipped. Otherwise a member sees their own, the
    org-visible ones and those explicitly shared with them (`shared_ids`).
    """
    where: list[ColumnElement[bool]] = [VirtualTable.organization_id == organization_id]
    if excluded_ids:
        where.append(VirtualTable.id.not_in(excluded_ids))
    if record_ids is not None:
        # Apply the edition before pagination so newer tables cannot displace its sources.
        where.append(
            VirtualTable.id.in_(
                select(VirtualTableRecord.table_id).where(
                    VirtualTableRecord.organization_id == organization_id,
                    VirtualTableRecord.id.in_(record_ids),
                )
            )
        )
    if not include_archived:
        where.append(VirtualTable.archived_at.is_(None))
    if not see_all:
        where.append(
            or_(
                VirtualTable.owner_user_id == user_id,
                VirtualTable.visibility == Visibility.ORG.value,
                VirtualTable.id.in_((shared_ids or []) + (managed_ids or [])),
            )
        )
    if search:
        where.append(
            or_(
                contains_ci(VirtualTable.name, search),
                contains_ci(VirtualTable.description, search),
            )
        )
    return where


async def list_tables_visible(
    db: AsyncSession,
    *,
    where: Sequence[ColumnElement[bool]],
    sort: TableSort = "name",
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[VirtualTable], int]:
    """The tables `where` admits, by name or by most recently changed, with the unpaged total.

    `last_change` also counts the latest write to one of a table's records, the
    change the Tables home shows; `updated_at` counts only the table's own.
    """
    if sort == "last_change":
        touched = func.coalesce(VirtualTable.updated_at, VirtualTable.created_at)
        # One probe of `virtual_table_records_table_changed_idx` per table.
        written = (
            select(
                func.max(
                    func.coalesce(VirtualTableRecord.updated_at, VirtualTableRecord.created_at)
                )
            )
            .where(VirtualTableRecord.table_id == VirtualTable.id)
            .correlate(VirtualTable)
            .scalar_subquery()
        )
        order_by = (
            func.greatest(touched, func.coalesce(written, touched)).desc(),
            VirtualTable.id.asc(),
        )
    elif sort == "updated_at":
        # `updated_at` is set only by `onupdate`, so a table never touched since
        # creation has it `NULL` - falling back to `created_at` is what keeps
        # such a table ranked by when it actually last changed, rather than
        # sorting before or after every table that has an `updated_at` at all.
        order_by = (
            func.coalesce(VirtualTable.updated_at, VirtualTable.created_at).desc(),
            VirtualTable.id.asc(),
        )
    else:
        order_by = (VirtualTable.name.asc(), VirtualTable.id.asc())
    items = await db.execute(
        select(VirtualTable).where(*where).order_by(*order_by).offset(skip).limit(limit)
    )
    total = await db.scalar(select(func.count(VirtualTable.id)).where(*where))
    return list(items.scalars().all()), total or 0


async def create_table(
    db: AsyncSession,
    *,
    organization_id: UUID,
    owner_user_id: UUID | None,
    name: str,
    description: str | None,
    visibility: str,
    icon: ResourceIconName | None = None,
) -> VirtualTable:
    table = VirtualTable(
        organization_id=organization_id,
        owner_user_id=owner_user_id,
        name=name,
        description=description,
        icon=icon,
        visibility=visibility,
        schema_version=1,
    )
    db.add(table)
    await db.flush()
    await db.refresh(table)
    return table


async def update_table(
    db: AsyncSession, *, table: VirtualTable, update_data: dict[str, Any]
) -> VirtualTable:
    for field, value in update_data.items():
        setattr(table, field, value)
    await db.flush()
    await db.refresh(table)
    return table


async def add_schema_version(
    db: AsyncSession,
    *,
    table_id: UUID,
    version: int,
    columns: list[dict[str, Any]],
    created_by: UUID | None,
) -> VirtualTableSchemaVersion:
    row = VirtualTableSchemaVersion(
        table_id=table_id, version=version, columns=columns, created_by=created_by
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def get_schema_version(
    db: AsyncSession, *, table_id: UUID, version: int
) -> VirtualTableSchemaVersion:
    """One version of a table's schema.

    Every table row names a version that was written in the same transaction, so a
    missing one is a broken invariant, not a request to refuse: it raises.
    """
    result = await db.execute(
        select(VirtualTableSchemaVersion).where(
            VirtualTableSchemaVersion.table_id == table_id,
            VirtualTableSchemaVersion.version == version,
        )
    )
    return result.scalar_one()


async def list_schema_versions(
    db: AsyncSession, *, table_id: UUID, version: int | None = None
) -> list[VirtualTableSchemaVersion]:
    result = await db.execute(
        select(VirtualTableSchemaVersion)
        .where(
            VirtualTableSchemaVersion.table_id == table_id,
            VirtualTableSchemaVersion.version == version if version is not None else true(),
        )
        .order_by(VirtualTableSchemaVersion.version.asc())
    )
    return list(result.scalars().all())


async def count_tables(db: AsyncSession, *, organization_id: UUID) -> int:
    """Every table the organization has, archived ones included.

    Archived ones count because ordinary tables retain their records and history,
    so it goes on costing what it cost.
    """
    count = await db.scalar(
        select(func.count(VirtualTable.id)).where(VirtualTable.organization_id == organization_id)
    )
    return count or 0


async def count_records_up_to(
    db: AsyncSession, *, table_id: UUID, organization_id: UUID, ceiling: int
) -> int:
    """How many records the table holds, counting no further than `ceiling`.

    Bounded so a create against a table at its limit reads `ceiling` index entries
    and not the whole table, which is all the answer "is there room" needs.
    """
    capped = (
        select(VirtualTableRecord.id)
        .where(
            VirtualTableRecord.table_id == table_id,
            VirtualTableRecord.organization_id == organization_id,
        )
        .limit(ceiling)
        .subquery()
    )
    count = await db.scalar(select(func.count()).select_from(capped))
    return count or 0


async def record_counts(
    db: AsyncSession, *, organization_id: UUID, table_ids: Sequence[UUID]
) -> dict[UUID, int]:
    """How many records each table holds, for a page of tables in one grouped query.

    A table with none is absent from the answer.
    """
    if not table_ids:
        return {}
    rows = await db.execute(
        select(VirtualTableRecord.table_id, func.count(VirtualTableRecord.id))
        .where(
            VirtualTableRecord.organization_id == organization_id,
            VirtualTableRecord.table_id.in_(table_ids),
        )
        .group_by(VirtualTableRecord.table_id)
    )
    return dict(rows.all())


async def search_titles(
    db: AsyncSession,
    *,
    organization_id: UUID,
    titles: Mapping[UUID, str],
    search: str,
    limit: int,
) -> list[tuple[UUID, UUID, str]]:
    """Records whose title contains `search`, newest change first: table, record, title.

    `titles` names each searched table's title column; no other table is searched.
    """
    if not titles:
        return []
    title = case(
        *(
            (VirtualTableRecord.table_id == table_id, VirtualTableRecord.values[column].astext)
            for table_id, column in titles.items()
        )
    )
    rows = await db.execute(
        select(VirtualTableRecord.table_id, VirtualTableRecord.id, title)
        .where(
            VirtualTableRecord.organization_id == organization_id,
            VirtualTableRecord.table_id.in_(list(titles)),
            title.icontains(search, autoescape=True),
        )
        .order_by(
            func.coalesce(VirtualTableRecord.updated_at, VirtualTableRecord.created_at).desc(),
            VirtualTableRecord.id.desc(),
        )
        .limit(limit)
    )
    return [(table_id, record_id, str(found)) for table_id, record_id, found in rows.all()]


async def current_columns(
    db: AsyncSession, *, tables: Sequence[VirtualTable]
) -> dict[UUID, list[dict[str, Any]]]:
    """Each table's current schema columns, for a page of tables in one query."""
    if not tables:
        return {}
    rows = await db.execute(
        select(VirtualTableSchemaVersion.table_id, VirtualTableSchemaVersion.columns).where(
            tuple_(VirtualTableSchemaVersion.table_id, VirtualTableSchemaVersion.version).in_(
                [(table.id, table.schema_version) for table in tables]
            )
        )
    )
    return dict(rows.all())


async def column_values(
    db: AsyncSession, *, table_id: UUID, column_id: UUID
) -> list[tuple[UUID, Any]]:
    """Every record's value for one column, by record id - those that hold one."""
    key = str(column_id)
    rows = await db.execute(
        select(VirtualTableRecord.id, VirtualTableRecord.values[key]).where(
            VirtualTableRecord.table_id == table_id, VirtualTableRecord.values.has_key(key)
        )
    )
    return [(record_id, value) for record_id, value in rows.all()]


async def records_without(db: AsyncSession, *, table_id: UUID, column_id: UUID) -> list[UUID]:
    """The ids of the records holding no value for one column, oldest first."""
    rows = await db.execute(
        select(VirtualTableRecord.id)
        .where(
            VirtualTableRecord.table_id == table_id,
            ~VirtualTableRecord.values.has_key(str(column_id)),
        )
        .order_by(VirtualTableRecord.created_at, VirtualTableRecord.id)
    )
    return list(rows.scalars().all())


async def take_numbers(db: AsyncSession, *, table_id: UUID, column_id: UUID, count: int) -> int:
    """Reserve the next `count` numbers of an automatic number column; the first of them.

    The upsert locks the column's counter row until the transaction ends, so
    concurrent inserts into one table take their numbers one after the other.
    """
    statement = (
        pg_insert(VirtualTableCounter)
        .values(table_id=table_id, column_id=column_id, last_value=count)
        .on_conflict_do_update(
            index_elements=[VirtualTableCounter.table_id, VirtualTableCounter.column_id],
            set_={"last_value": VirtualTableCounter.last_value + count},
        )
        .returning(VirtualTableCounter.last_value)
    )
    last = (await db.execute(statement)).scalar_one()
    return last - count + 1


_REWRITE_BATCH = 1_000
"""Records rewritten per statement: one round trip each, not one per record."""


async def database_time(db: AsyncSession) -> datetime:
    """The database's clock now - the one a record's `created_at` and `updated_at` read."""
    return (await db.execute(select(func.clock_timestamp()))).scalar_one()


async def oversized(
    db: AsyncSession, *, table_id: UUID, record_ids: Sequence[UUID], limit: int
) -> list[tuple[UUID, dict[str, Any]]]:
    """The records named whose values may be over `limit` bytes, with their values.

    Postgres prints JSONB with spaces, never shorter than the compact JSON the limit
    measures, so this keeps every record over it and the caller measures exactly.
    """
    found: list[tuple[UUID, dict[str, Any]]] = []
    for start in range(0, len(record_ids), _REWRITE_BATCH):
        rows = await db.execute(
            select(VirtualTableRecord.id, VirtualTableRecord.values).where(
                VirtualTableRecord.table_id == table_id,
                VirtualTableRecord.id.in_(record_ids[start : start + _REWRITE_BATCH]),
                func.octet_length(cast(VirtualTableRecord.values, Text)) > limit,
            )
        )
        found.extend(rows.tuples().all())
    return found


async def rewrite_column(
    db: AsyncSession,
    *,
    table_id: UUID,
    column_id: UUID,
    values: Sequence[tuple[UUID, Any]],
    updated_by: UUID | None,
    source: dict[str, str | int | bool | None],
) -> dict[UUID, int]:
    """Set one column's value on each record named, bumping its revision.

    A value of None takes the key out, as an empty cell is stored. The bumped
    revision makes an edit made against the old value a conflict, not a write of a
    value its column no longer accepts. The cell's fill meta goes with the old value,
    as a person's edit takes it: an agent's answer and sources describe a value that
    is no longer there (#3959 review). Returns each rewritten record's new revision.
    """
    key = str(column_id)
    kept = [(record_id, value) for record_id, value in values if value is not None]
    cleared = [record_id for record_id, value in values if value is None]
    stamp = {
        "revision": VirtualTableRecord.revision + 1,
        "updated_by": updated_by,
        "updated_source": source,
        "cell_meta": func.nullif(
            VirtualTableRecord.cell_meta.op("-")(key), func.jsonb_build_object()
        ),
    }
    revisions: dict[UUID, int] = {}
    for start in range(0, len(kept), _REWRITE_BATCH):
        cells = sa_values(
            sa_column("rid", PG_UUID(as_uuid=True)), sa_column("cell", JSONB), name="cells"
        ).data(kept[start : start + _REWRITE_BATCH])
        rows = await db.execute(
            update(VirtualTableRecord)
            .where(VirtualTableRecord.table_id == table_id, VirtualTableRecord.id == cells.c.rid)
            .values(values=func.jsonb_set(VirtualTableRecord.values, [key], cells.c.cell), **stamp)
            .returning(VirtualTableRecord.id, VirtualTableRecord.revision)
            .execution_options(synchronize_session=False)
        )
        revisions.update(rows.tuples().all())
    for start in range(0, len(cleared), _REWRITE_BATCH):
        rows = await db.execute(
            update(VirtualTableRecord)
            .where(
                VirtualTableRecord.table_id == table_id,
                VirtualTableRecord.id.in_(cleared[start : start + _REWRITE_BATCH]),
            )
            .values(values=VirtualTableRecord.values.op("-")(key), **stamp)
            .returning(VirtualTableRecord.id, VirtualTableRecord.revision)
            .execution_options(synchronize_session=False)
        )
        revisions.update(rows.tuples().all())
    return revisions


async def count_records_without_value(db: AsyncSession, *, table_id: UUID, column_id: UUID) -> int:
    """How many records hold nothing for a column - what stops it becoming required."""
    count = await db.scalar(
        select(func.count(VirtualTableRecord.id)).where(
            VirtualTableRecord.table_id == table_id,
            ~VirtualTableRecord.values.has_key(str(column_id)),
        )
    )
    return count or 0


# -- records -----------------------------------------------------------------


async def get_record(
    db: AsyncSession,
    record_id: UUID,
    *,
    table_id: UUID,
    organization_id: UUID,
    for_update: bool = False,
) -> VirtualTableRecord | None:
    query = select(VirtualTableRecord).where(
        VirtualTableRecord.id == record_id,
        VirtualTableRecord.table_id == table_id,
        VirtualTableRecord.organization_id == organization_id,
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def get_records_by_ids(
    db: AsyncSession, record_ids: Collection[UUID], *, table_id: UUID, organization_id: UUID
) -> list[VirtualTableRecord]:
    """The records of one table among `record_ids`; an id it does not hold is left out."""
    found: list[VirtualTableRecord] = []
    ids = list(record_ids)
    for start in range(0, len(ids), _REWRITE_BATCH):
        result = await db.execute(
            select(VirtualTableRecord).where(
                VirtualTableRecord.id.in_(ids[start : start + _REWRITE_BATCH]),
                VirtualTableRecord.table_id == table_id,
                VirtualTableRecord.organization_id == organization_id,
            )
        )
        found.extend(result.scalars())
    return found


async def get_record_by_external_id(
    db: AsyncSession,
    external_id: str,
    *,
    table_id: UUID,
    organization_id: UUID,
    for_update: bool = False,
) -> VirtualTableRecord | None:
    query = select(VirtualTableRecord).where(
        VirtualTableRecord.external_id == external_id,
        VirtualTableRecord.table_id == table_id,
        VirtualTableRecord.organization_id == organization_id,
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def record_exists(
    db: AsyncSession, external_id: str, *, table_id: UUID, organization_id: UUID
) -> bool:
    found = await db.scalar(
        select(VirtualTableRecord.id).where(
            VirtualTableRecord.external_id == external_id,
            VirtualTableRecord.table_id == table_id,
            VirtualTableRecord.organization_id == organization_id,
        )
    )
    return found is not None


async def insert_record(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    external_id: str | None,
    schema_version: int,
    values: dict[str, CellValue],
    created_by: UUID | None,
    source: dict[str, str | int | bool | None] | None = None,
) -> VirtualTableRecord | None:
    """Insert a record at revision 1, or `None` if that external id is already taken.

    The conflict target is the partial unique index on `(table_id, external_id)`,
    so two concurrent inserts of one external id cannot both succeed: the second
    waits for the first to commit, then finds the row and returns nothing.
    """
    # The clock, not `now()`: that is when the transaction began, so every record
    # a batch, an imported file or a workflow's loop wrote got one instant and the
    # id tiebreak shuffled them out of the order they were written in. Read once,
    # in a CTE - a volatile one is evaluated once however often it is referenced.
    clock = select(func.clock_timestamp().label("at")).cte("written_at")
    written_at = select(clock.c.at).scalar_subquery()
    statement = (
        pg_insert(VirtualTableRecord)
        .add_cte(clock)
        .values(
            id=uuid4(),
            organization_id=organization_id,
            table_id=table_id,
            external_id=external_id,
            schema_version=schema_version,
            values=values,
            revision=1,
            created_by=created_by,
            updated_by=created_by,
            created_source=source,
            updated_source=source,
            # One stamp for both, so a record nobody has edited sorts by when it was
            # created rather than falling behind every edited one as a NULL would.
            created_at=written_at,
            updated_at=written_at,
        )
        .on_conflict_do_nothing(
            index_elements=["table_id", "external_id"],
            index_where=text("external_id IS NOT NULL"),
        )
        .returning(VirtualTableRecord)
        .execution_options(populate_existing=True)
    )
    result = await db.execute(statement)
    return result.scalar_one_or_none()


async def update_record(
    db: AsyncSession,
    *,
    record: VirtualTableRecord,
    values: dict[str, CellValue],
    schema_version: int,
    updated_by: UUID | None,
    source: dict[str, str | int | bool | None] | None = None,
) -> VirtualTableRecord:
    """Write new values and advance the revision. The caller holds the row lock."""
    record.values = values
    record.schema_version = schema_version
    record.revision = record.revision + 1
    record.updated_by = updated_by
    record.updated_source = source
    await db.flush()
    await db.refresh(record)
    return record


async def delete_record(db: AsyncSession, record: VirtualTableRecord) -> None:
    await db.delete(record)
    await db.flush()


def _cell(column_id: UUID) -> ColumnElement[Any]:
    return VirtualTableRecord.values[str(column_id)]


def _typed(column_id: UUID, kind: SqlKind) -> ColumnElement[Any]:
    """A cell as a typed SQL value, for comparing and sorting."""
    raw = _cell(column_id).astext
    match kind:
        case SqlKind.NUMERIC:
            return cast(raw, Numeric)
        case SqlKind.INTEGER:
            return cast(raw, BigInteger)
        case SqlKind.BOOLEAN:
            return cast(raw, Boolean)
        case SqlKind.DATE:
            return cast(raw, Date)
        case SqlKind.DATETIME:
            return cast(raw, DateTime(timezone=True))
        case _:
            return raw


def _operand(kind: SqlKind, value: object) -> object:
    """A validated operand as the Python type the driver binds for this SQL type."""
    match kind:
        case SqlKind.NUMERIC:
            return Decimal(str(value))
        case SqlKind.DATE:
            return date.fromisoformat(str(value))
        case SqlKind.DATETIME:
            return datetime.fromisoformat(str(value))
        case _:
            return value


def _predicate(clause: FilterClause) -> ColumnElement[bool]:
    column_id = clause.column_id
    if clause.op == "is_null":
        present = VirtualTableRecord.values.has_key(str(column_id))
        return ~present if clause.value else present
    if clause.kind is SqlKind.ARRAY:
        return _cell(column_id).contains([clause.value])
    cell = _typed(column_id, clause.kind)
    if clause.op == "in":
        values = clause.value if isinstance(clause.value, list) else []
        return cell.in_([_operand(clause.kind, item) for item in values])
    if clause.op == "contains":
        return contains_ci(cell, str(clause.value))
    if clause.op == "starts_with":
        return cell.startswith(str(clause.value), autoescape=True)
    operand = _operand(clause.kind, clause.value)
    match clause.op:
        case "eq":
            return cell == operand
        case "ne":
            return cell != operand
        case "lt":
            return cell < operand
        case "lte":
            return cell <= operand
        case "gt":
            return cell > operand
        case _:
            return cell >= operand


def _search_predicate(search: SearchClause) -> ColumnElement[bool]:
    matches = [
        contains_ci(_cell(column_id).astext, search.term) for column_id in search.text_columns
    ]
    for column_id, many, option_ids in search.options:
        if many:
            matches.append(_cell(column_id).has_any(array(option_ids)))
        else:
            matches.append(_cell(column_id).astext.in_(option_ids))
    # Nothing searchable, or no option labelled that way: a search nothing can meet.
    return or_(*matches) if matches else false()


def _matching(
    table_id: UUID,
    organization_id: UUID,
    filters: list[FilterClause],
    search: SearchClause | None,
) -> ColumnElement[bool]:
    """The records of one table a listing or a count reads: its tenant's, meeting every clause."""
    return and_(
        VirtualTableRecord.table_id == table_id,
        VirtualTableRecord.organization_id == organization_id,
        *[_predicate(clause) for clause in filters],
        *([] if search is None else [_search_predicate(search)]),
    )


async def count_records(
    db: AsyncSession,
    *,
    table_id: UUID,
    organization_id: UUID,
    filters: list[FilterClause],
    search: SearchClause | None,
    cap: int,
) -> int:
    """How many records match, counting no further than `cap + 1`.

    Counting stops there so a count of a huge table costs a bounded scan: the
    caller learns the exact number up to the cap, and that there are more past it.
    """
    matching = (
        select(VirtualTableRecord.id)
        .where(_matching(table_id, organization_id, filters, search))
        .limit(cap + 1)
        .subquery()
    )
    return (await db.execute(select(func.count()).select_from(matching))).scalar_one()


def _order(sort: SortClause) -> tuple[ColumnElement[Any], ...]:
    """The total order of a listing: the sort, then the record id that breaks every tie.

    Records with no value in the sorted column come last in either direction. A
    `created_at` sort breaks its ties on the id in its own direction, and every
    other sort on the id ascending.
    """
    desc = sort.direction == "desc"
    record_id = VirtualTableRecord.id
    if sort.column_id is None and sort.field != "updated_at":
        # The default listing, and the one an index serves:
        # `virtual_table_records_table_created_idx` is `(table_id, created_at, id)`,
        # read forwards or backwards. That takes no `NULLS LAST` - a no-op on a NOT
        # NULL column, but one the planner does not see through - and a tiebreak
        # running the same way as the key: `created_at DESC, id ASC` is an order no
        # scan of the index produces, so "latest first" sorted every matching
        # record to return one page.
        created = VirtualTableRecord.created_at
        return (created.desc(), record_id.desc()) if desc else (created.asc(), record_id.asc())
    key = (
        VirtualTableRecord.updated_at
        if sort.column_id is None
        else _typed(sort.column_id, sort.kind)
    )
    return (key.desc().nulls_last() if desc else key.asc().nulls_last(), record_id.asc())


async def list_records(
    db: AsyncSession,
    *,
    table_id: UUID,
    organization_id: UUID,
    filters: list[FilterClause],
    sort: SortClause,
    skip: int,
    limit: int,
    search: SearchClause | None = None,
) -> list[VirtualTableRecord]:
    """A page of records, in the total order of :func:`_order`."""
    query = (
        select(VirtualTableRecord)
        .where(_matching(table_id, organization_id, filters, search))
        .order_by(*_order(sort))
        .offset(skip)
        .limit(limit)
    )
    result = await db.execute(query)
    return list(result.scalars().all())


async def stream_export_records(
    db: AsyncSession,
    *,
    table_id: UUID,
    organization_id: UUID,
    filters: list[FilterClause],
    sort: SortClause,
    search: SearchClause | None,
    max_records: int,
    batch_records: int,
    batch_bytes: int,
) -> AsyncGenerator[list[VirtualTableRecord]]:
    """Read one ordered snapshot, with bounded driver prefetch and output batches.

    Four records per cursor fetch bound raw prefetch at four times the record
    byte ceiling. Sizes are measured before TOAST compression. Avoid OFFSET:
    small byte-bounded pages must not re-scan and re-size preceding rows.
    """
    result = await db.stream(
        select(
            VirtualTableRecord,
            (func.octet_length(cast(VirtualTableRecord.values, Text)) + 256).label("bytes"),
        )
        .where(_matching(table_id, organization_id, filters, search))
        .order_by(*_order(sort))
        .limit(max_records)
        .execution_options(yield_per=4)
    )
    batch: list[VirtualTableRecord] = []
    size = 0
    try:
        async for record, record_bytes in result:
            if batch and (len(batch) >= batch_records or size + record_bytes > batch_bytes):
                yield batch
                batch = []
                size = 0
            batch.append(record)
            size += record_bytes
        if batch:
            yield batch
    finally:
        await result.close()


class RecordCells(NamedTuple):
    """A record with only some of its cells: a `RecordRead`'s fields, `values` projected.

    `RecordRead.model_validate(cells)` reads it as it reads a row.
    """

    id: UUID
    table_id: UUID
    external_id: str | None
    schema_version: int
    revision: int
    created_at: datetime
    updated_at: datetime | None
    created_by: UUID | None
    updated_by: UUID | None
    values: dict[str, Any]
    cell_meta: dict[str, Any] | None


def _projected(keys: Sequence[str]) -> ColumnElement[dict[str, Any]]:
    """A record's `values` with only the cells under `keys`, built in the database.

    A scalar subquery over `jsonb_each` rather than `jsonb_build_object`, which
    takes at most 100 arguments. Typed `JSONB` so the driver hands back a mapping.
    """
    cells = func.jsonb_each(VirtualTableRecord.values).table_valued("key", "value").alias("cells")
    return (
        select(
            func.coalesce(
                func.jsonb_object_agg(cells.c.key, cells.c.value),
                literal_column("'{}'::jsonb"),
                type_=JSONB,
            )
        )
        .select_from(cells)
        .where(cells.c.key == any_(literal(list(keys), type_=ARRAY(Text))))
        .correlate(VirtualTableRecord)
        .scalar_subquery()
    )


def _size(keys: Sequence[str]) -> ColumnElement[int]:
    """How many bytes the projected cells take as JSON text."""
    return func.octet_length(cast(_projected(keys), Text))


def _among(
    record_ids: Collection[UUID], table_id: UUID, organization_id: UUID
) -> ColumnElement[bool]:
    """The records of one table, in its tenant, among `record_ids`: one array parameter
    however many ids there are, so the read is one statement."""
    return and_(
        VirtualTableRecord.id
        == any_(literal(list(record_ids), type_=ARRAY(PG_UUID(as_uuid=True)))),
        VirtualTableRecord.table_id == table_id,
        VirtualTableRecord.organization_id == organization_id,
    )


async def list_record_sizes(
    db: AsyncSession,
    *,
    table_id: UUID,
    organization_id: UUID,
    filters: list[FilterClause],
    search: SearchClause | None,
    sort: SortClause,
    limit: int,
    keys: Sequence[str],
) -> list[tuple[UUID, int]]:
    """The first `limit` matching records' ids, in :func:`list_records`' order, each with
    the size of its cells under `keys`. No cell crosses the wire, only its size."""
    result = await db.execute(
        select(VirtualTableRecord.id, _size(keys))
        .where(_matching(table_id, organization_id, filters, search))
        .order_by(*_order(sort))
        .limit(limit)
    )
    return [(row[0], row[1]) for row in result.all()]


async def get_record_sizes_by_ids(
    db: AsyncSession,
    record_ids: Collection[UUID],
    *,
    table_id: UUID,
    organization_id: UUID,
    keys: Sequence[str],
) -> dict[UUID, int]:
    """The size of each record's cells under `keys`; an id the table does not hold is left out."""
    result = await db.execute(
        select(VirtualTableRecord.id, _size(keys)).where(
            _among(record_ids, table_id, organization_id)
        )
    )
    return {row[0]: row[1] for row in result.all()}


async def get_record_cells_by_ids(
    db: AsyncSession,
    record_ids: Collection[UUID],
    *,
    table_id: UUID,
    organization_id: UUID,
    keys: Sequence[str],
) -> list[RecordCells]:
    """The records among `record_ids` with only their cells under `keys`, in no set order.

    An id the table does not hold is left out.
    """
    record = VirtualTableRecord
    result = await db.execute(
        select(
            record.id,
            record.table_id,
            record.external_id,
            record.schema_version,
            record.revision,
            record.created_at,
            record.updated_at,
            record.created_by,
            record.updated_by,
            _projected(keys),
            record.cell_meta,
        ).where(_among(record_ids, table_id, organization_id))
    )
    return [RecordCells(*row) for row in result.all()]


async def set_statement_timeout(db: AsyncSession, *, ms: int) -> None:
    """Limit each later statement of this transaction to `ms` milliseconds (`SET LOCAL`).

    `ms` must be at least 1: Postgres reads `0` as no limit.
    """
    await db.execute(text("SELECT set_config('statement_timeout', :ms, true)"), {"ms": str(ms)})


async def statement_timeout(db: AsyncSession) -> str:
    """This transaction's `statement_timeout`, as Postgres reports it: `0`, `2s`, `150ms`."""
    result = await db.execute(text("SELECT current_setting('statement_timeout')"))
    return str(result.scalar_one())


async def restore_statement_timeout(db: AsyncSession, *, setting: str) -> None:
    """Put back a `statement_timeout` read by `statement_timeout`, for the rest of the transaction."""
    await db.execute(
        text("SELECT set_config('statement_timeout', :setting, true)"), {"setting": setting}
    )


# -- history, outbox, receipts -----------------------------------------------


async def add_history(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    revision: int,
    operation: str,
    actor_user_id: UUID | None,
    source: dict[str, Any],
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> VirtualTableRecordHistory:
    row = VirtualTableRecordHistory(
        organization_id=organization_id,
        table_id=table_id,
        record_id=record_id,
        revision=revision,
        operation=operation,
        actor_user_id=actor_user_id,
        source=source,
        before=before,
        after=after,
    )
    db.add(row)
    await db.flush()
    return row


async def record_history(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    after_revision: int = 0,
    skip: int = 0,
    limit: int | None = None,
) -> list[VirtualTableRecordHistory]:
    """A record's history rows past `after_revision`, newest first."""
    query = (
        select(VirtualTableRecordHistory)
        .where(
            VirtualTableRecordHistory.organization_id == organization_id,
            VirtualTableRecordHistory.table_id == table_id,
            VirtualTableRecordHistory.record_id == record_id,
            VirtualTableRecordHistory.revision > after_revision,
        )
        .order_by(VirtualTableRecordHistory.revision.desc())
        .offset(skip)
        .limit(limit)
    )
    return list((await db.scalars(query)).all())


async def conversion_revisions(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    before_revision: int,
    since: datetime,
) -> list[VirtualTableRecordHistory]:
    """The record's type-change rows below `before_revision` stamped after `since`.

    With `since` the schema in force when the row at `before_revision` was written,
    these are the columns the same conversion rewrote before it: an earlier one
    published its schema, and so sits before `since`.
    """
    query = select(VirtualTableRecordHistory).where(
        VirtualTableRecordHistory.organization_id == organization_id,
        VirtualTableRecordHistory.table_id == table_id,
        VirtualTableRecordHistory.record_id == record_id,
        VirtualTableRecordHistory.revision < before_revision,
        VirtualTableRecordHistory.operation == "retype",
        VirtualTableRecordHistory.created_at > since,
    )
    return list((await db.scalars(query)).all())


@dataclass(frozen=True)
class CellChange:
    """One history row's view of one cell: what it held before and after, `None` when empty."""

    record_id: UUID
    at: datetime
    before: str | None
    after: str | None


async def cell_history(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_ids: Sequence[UUID],
    column_key: str,
) -> list[CellChange]:
    """Every create or update of these records that set the cell, each record's in
    revision order.

    An update names only the cells it changed, and one absent from a side was empty
    there; a create holds the whole record. `created_at` is its transaction's start,
    so two overlapping writes to one record can carry times in the opposite order
    to their revisions: the revision is the order they happened in (#3959 review).
    """
    if not record_ids:
        return []
    history = VirtualTableRecordHistory
    query = (
        select(
            history.record_id,
            history.created_at,
            history.before[column_key].astext,
            history.after[column_key].astext,
        )
        .where(
            history.organization_id == organization_id,
            history.table_id == table_id,
            history.record_id.in_(record_ids),
            history.operation.in_(("create", "update", "retype")),
            or_(history.after.has_key(column_key), history.before.has_key(column_key)),
        )
        .order_by(history.record_id, history.revision)
    )
    return [
        CellChange(record_id=record_id, at=at, before=before, after=after)
        for record_id, at, before, after in (await db.execute(query)).all()
    ]


async def add_history_rows(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    operation: str,
    actor_user_id: UUID | None,
    source: dict[str, Any],
    rows: Sequence[tuple[UUID, int, dict[str, Any] | None, dict[str, Any] | None]],
) -> None:
    """One history row per `(record_id, revision, before, after)`, a batch per statement."""
    for start in range(0, len(rows), _REWRITE_BATCH):
        await db.execute(
            pg_insert(VirtualTableRecordHistory),
            [
                {
                    "organization_id": organization_id,
                    "table_id": table_id,
                    "record_id": record_id,
                    "revision": revision,
                    "operation": operation,
                    "actor_user_id": actor_user_id,
                    "source": source,
                    "before": before,
                    "after": after,
                }
                for record_id, revision, before, after in rows[start : start + _REWRITE_BATCH]
            ],
        )


async def add_outbox(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    event_type: str,
    payload: dict[str, Any],
) -> VirtualTableOutbox:
    row = VirtualTableOutbox(
        organization_id=organization_id,
        table_id=table_id,
        record_id=record_id,
        event_type=event_type,
        payload=payload,
        # When the row is written, not when its transaction began (`now()`): a
        # write that waited on a trigger's activation lock has to land after it.
        created_at=func.clock_timestamp(),
    )
    db.add(row)
    await db.flush()
    return row


async def delete_receipts_for_table(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID
) -> None:
    """Remove every receipt that names this table, before the table itself goes.

    A receipt holds the whole record a keyed write returned, and has no foreign key
    to the table. A record write names it inside `outcome` at `record.table_id`, a
    table creation at `id`, and a batch - whose outcome holds the refused rows'
    details - in the `table_id` column. A record deletion's receipt holds only the
    record id, so it carries no values and cannot be matched. An expired receipt
    still holds its values until the retention sweep reaches it, so age is no
    reason to keep one.
    """
    table = str(table_id)
    await db.execute(
        delete(VirtualTableReceipt).where(
            VirtualTableReceipt.organization_id == organization_id,
            or_(
                VirtualTableReceipt.table_id == table_id,
                VirtualTableReceipt.outcome["record"]["table_id"].astext == table,
                and_(
                    VirtualTableReceipt.operation == "table.create",
                    VirtualTableReceipt.outcome["id"].astext == table,
                ),
            ),
        )
    )


async def delete_expired_receipt(
    db: AsyncSession,
    *,
    organization_id: UUID,
    principal_id: UUID,
    operation: str,
    operation_key: str,
    cutoff: datetime,
) -> None:
    """Remove this exact key's receipt if it was created before `cutoff`.

    A receipt past its lifetime must not answer a retry, whether or not the retention
    sweep has reached it yet, so a claim clears its own key's expired receipt first and
    then claims as if there had never been one. Only this key's row: the sweep is what
    reclaims the rest.
    """
    await db.execute(
        delete(VirtualTableReceipt).where(
            VirtualTableReceipt.organization_id == organization_id,
            VirtualTableReceipt.principal_id == principal_id,
            VirtualTableReceipt.operation == operation,
            VirtualTableReceipt.operation_key == operation_key,
            VirtualTableReceipt.created_at < cutoff,
        )
    )


async def claim_receipt(
    db: AsyncSession,
    *,
    organization_id: UUID,
    principal_id: UUID,
    operation: str,
    operation_key: str,
    payload_hash: str,
    table_id: UUID | None = None,
) -> VirtualTableReceipt | None:
    """Claim an operation key, or `None` if this principal already used it for this operation.

    A concurrent claim of the same key waits for the first transaction to end.
    If that one committed the claim finds the row and returns nothing; if it
    rolled back the claim succeeds, because nothing was written.
    """
    statement = (
        pg_insert(VirtualTableReceipt)
        .values(
            id=uuid4(),
            organization_id=organization_id,
            principal_id=principal_id,
            operation=operation,
            operation_key=operation_key,
            payload_hash=payload_hash,
            outcome={},
            table_id=table_id,
        )
        .on_conflict_do_nothing(constraint="uq_virtual_table_receipt_key")
        .returning(VirtualTableReceipt)
        .execution_options(populate_existing=True)
    )
    result = await db.execute(statement)
    return result.scalar_one_or_none()


async def read_receipt(
    db: AsyncSession,
    *,
    organization_id: UUID,
    principal_id: UUID,
    operation: str,
    operation_key: str,
) -> VirtualTableReceipt:
    """The receipt a failed :func:`claim_receipt` collided with. It exists, so this raises if not."""
    result = await db.execute(
        select(VirtualTableReceipt).where(
            VirtualTableReceipt.organization_id == organization_id,
            VirtualTableReceipt.principal_id == principal_id,
            VirtualTableReceipt.operation == operation,
            VirtualTableReceipt.operation_key == operation_key,
        )
    )
    return result.scalar_one()


async def set_receipt_outcome(
    db: AsyncSession, *, receipt: VirtualTableReceipt, outcome: dict[str, Any]
) -> None:
    receipt.outcome = outcome
    await db.flush()


async def create_media(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, mime_type: str, data: bytes
) -> VirtualTableMedia:
    """Persist an image in its quota admission transaction."""
    media = VirtualTableMedia(
        organization_id=organization_id, table_id=table_id, mime_type=mime_type, data=data
    )
    db.add(media)
    await db.flush()
    await db.refresh(media)
    return media


async def find_media(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, data: bytes
) -> VirtualTableMedia | None:
    """An image this table already holds with exactly these bytes, if any."""
    return await db.scalar(
        select(VirtualTableMedia)
        .where(
            VirtualTableMedia.organization_id == organization_id,
            VirtualTableMedia.table_id == table_id,
            VirtualTableMedia.data == data,
        )
        .limit(1)
    )


async def media_exists(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, media_id: UUID
) -> bool:
    """Whether the table still holds this image, without reading its bytes."""
    found = await db.scalar(
        select(VirtualTableMedia.id).where(
            VirtualTableMedia.organization_id == organization_id,
            VirtualTableMedia.table_id == table_id,
            VirtualTableMedia.id == media_id,
        )
    )
    return found is not None


async def get_media(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, media_id: UUID
) -> VirtualTableMedia | None:
    """Resolve an image only inside its tenant and table."""
    return await db.scalar(
        select(VirtualTableMedia).where(
            VirtualTableMedia.organization_id == organization_id,
            VirtualTableMedia.table_id == table_id,
            VirtualTableMedia.id == media_id,
        )
    )


async def delete_unused_media(
    db: AsyncSession, *, organization_id: UUID, table_id: UUID, media_id: UUID
) -> None:
    """Discard an abandoned upload, preserving every live or historical reference.

    The caller holds the organization's storage lock, as record writers do.
    A UUID substring match is conservative: an incidental mention retains bytes.
    """
    needle = f"%{media_id}%"
    records = (
        select(VirtualTableRecord.id)
        .where(
            VirtualTableRecord.organization_id == organization_id,
            VirtualTableRecord.table_id == table_id,
            cast(VirtualTableRecord.values, Text).ilike(needle),
        )
        .exists()
    )
    history = (
        select(VirtualTableRecordHistory.id)
        .where(
            VirtualTableRecordHistory.organization_id == organization_id,
            VirtualTableRecordHistory.table_id == table_id,
            or_(
                cast(VirtualTableRecordHistory.before, Text).ilike(needle),
                cast(VirtualTableRecordHistory.after, Text).ilike(needle),
            ),
        )
        .exists()
    )
    await db.execute(
        delete(VirtualTableMedia).where(
            VirtualTableMedia.organization_id == organization_id,
            VirtualTableMedia.table_id == table_id,
            VirtualTableMedia.id == media_id,
            ~records,
            ~history,
        )
    )
    await db.flush()


class TableChange(NamedTuple):
    """The latest change to a table after a moment: what changed, and who changed it."""

    kind: str
    actor_user_id: UUID | None


async def change_since(
    db: AsyncSession, table: VirtualTable, since: datetime
) -> TableChange | None:
    """Whether anything changed `table` after `since`: its records, its views or its schema.

    Records are read from their history, so a record written and deleted since counts.
    A view's owner is who changed it; a schema or settings change names nobody here.
    """
    from app.db.models.table_view import TableView

    record = (
        await db.execute(
            select(VirtualTableRecordHistory.actor_user_id)
            .where(
                VirtualTableRecordHistory.organization_id == table.organization_id,
                VirtualTableRecordHistory.table_id == table.id,
                VirtualTableRecordHistory.created_at > since,
            )
            .order_by(VirtualTableRecordHistory.created_at.desc())
            .limit(1)
        )
    ).first()
    if record is not None:
        return TableChange("records", record.actor_user_id)
    view = (
        await db.execute(
            select(TableView.owner_user_id)
            .where(
                TableView.organization_id == table.organization_id,
                TableView.table_id == table.id,
                or_(TableView.created_at > since, TableView.updated_at > since),
            )
            .order_by(TableView.updated_at.desc())
            .limit(1)
        )
    ).first()
    if view is not None:
        return TableChange("views", view.owner_user_id)
    if table.updated_at is not None and table.updated_at > since:
        return TableChange("table", None)
    return None


class RecentRecord(NamedTuple):
    record: VirtualTableRecord
    changed_at: datetime
    mentioned: bool
    discussed: bool
    participated: bool
    stalled: bool


async def recent_records(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_ids: Sequence[UUID],
    user_id: UUID,
    since: datetime,
    as_of: datetime,
    limit: int,
    record_ids: Collection[UUID] | None = None,
) -> list[RecentRecord]:
    """One current revision per live record, including edits to its discussion."""
    if not table_ids:
        return []
    record, comment = VirtualTableRecord, RecordComment
    quiet = timedelta(days=3)
    commented = func.coalesce(comment.updated_at, comment.created_at)
    threads = (
        select(
            comment.record_id,
            func.max(commented).label("last_at"),
            func.bool_or(
                and_(commented > since, comment.mentions.contains([{"id": str(user_id)}]))
            ).label("mentioned"),
        )
        .where(
            comment.organization_id == organization_id,
            comment.table_id.in_(table_ids),
            commented > since - quiet,
        )
        .group_by(comment.record_id)
        .subquery()
    )
    participated = (
        select(comment.id)
        .where(
            comment.organization_id == organization_id,
            comment.record_id == record.id,
            comment.table_id == record.table_id,
            comment.author_user_id == user_id,
        )
        .exists()
    )
    written = func.coalesce(record.updated_at, record.created_at)
    changed = func.greatest(written, threads.c.last_at)
    # A card crosses the threshold once. Any write or comment restarts the wait.
    # Only the board binding gives a select option a task status meaning.
    status = func.jsonb_extract_path_text(record.values, TaskBoard.column_ids["status"].astext)
    person = func.jsonb_extract_path_text(
        record.values, TaskBoard.column_ids["assignee_user_id"].astext
    )
    responsible = or_(
        person == str(user_id),
        and_(
            TaskBoard.scope_kind == "private",
            TaskBoard.scope_id == user_id,
        ),
    )
    active = or_(
        *(
            status == TaskBoard.status_ids[key].astext
            for key in ("in_progress", "blocked", "waiting_for_user")
        )
    )
    stalled = and_(
        TaskBoard.id.is_not(None),
        responsible,
        active,
        changed > since - quiet,
        changed <= as_of - quiet,
    )
    closed = or_(
        status == TaskBoard.status_ids["done"].astext,
        status == TaskBoard.status_ids["cancelled"].astext,
    )
    discussion = func.coalesce(threads.c.last_at > since, false())
    rows = await db.execute(
        select(
            record,
            changed,
            func.coalesce(threads.c.mentioned, false()),
            discussion,
            participated,
            func.coalesce(stalled, false()),
        )
        .outerjoin(threads, threads.c.record_id == record.id)
        .outerjoin(
            TaskBoard,
            and_(
                TaskBoard.table_id == record.table_id, TaskBoard.organization_id == organization_id
            ),
        )
        .where(
            record.organization_id == organization_id,
            record.table_id.in_(table_ids),
            record.id.in_(record_ids) if record_ids is not None else true(),
            or_(changed > since, stalled),
            or_(TaskBoard.id.is_(None), discussion, and_(responsible, ~closed)),
        )
        .order_by(func.coalesce(threads.c.mentioned, false()).desc(), changed.desc(), record.id)
        .limit(limit)
    )
    return [RecentRecord(*row) for row in rows.tuples()]
