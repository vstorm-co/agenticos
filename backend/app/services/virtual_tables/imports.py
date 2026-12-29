"""A CSV file imported into a table in the background, however large.

The browser sends the file in parts of `PART_BYTES`, every one that long but the
last, and the worker reads it from file storage a window at a time: each complete
row in the window becomes a record through the batch create a console import
uses, refused rows are counted and the first of them kept with their line, and
the byte the next row starts at is saved in the transaction that wrote the rows
before it. A worker that dies re-reads no row it already wrote; a person who closes
the tab finds the import's progress on the table.

A cell is read as the console's import reads one (`csv-cells.ts`): an empty cell is
no value, a number may use a decimal comma, a yes/no is `true`/`yes`/`1` or their
opposites, a select names its options by label or id - several separated by `;` -
and a leading `'` an export added is taken off. Whatever else a value must be, the
column's validator decides, refusing the row with the reason.

The file stops being read when it ends, when a person stops it, when the table is
full - the rows after that are not imported, which the table's capacity said
before the upload began - or when the member it runs as loses the table.
"""

import csv
import hashlib
import io
import logging
import math
import re
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import JsonValue
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.services.authz.types import Principal
from app.core.permissions import Perm
from app.db.models.table_import import ImportState, ImportStop, TableImport
from app.db.models.virtual_table import VirtualTable
from app.db.session import get_worker_db_context
from app.repositories import table_import_repo, virtual_table_repo
from app.repositories.table_column_fill import Runner
from app.schemas.virtual_table import (
    IMPORT_EXTERNAL_ID,
    MAX_BATCH,
    MAX_IMPORT_COLUMNS,
    CellValue,
    ColumnDef,
    ImportCreate,
    ImportFailure,
    ImportRead,
    RecordBatchCreate,
    RecordCreate,
    TableImports,
)
from app.services.background_jobs import enqueue
from app.services.file_storage import BaseFileStorage, get_file_storage
from app.services.virtual_tables import quotas
from app.services.virtual_tables._base import Operations
from app.services.virtual_tables.exceptions import QuotaExceededError, TableArchivedError
from app.services.virtual_tables.fills import runner_context, runner_for
from app.services.virtual_tables.presentation import AmbiguousOptionError, match_option
from app.services.virtual_tables.records import RecordOperations
from app.services.virtual_tables.types import MAX_RATING, OPTION_TYPES, READ_ONLY_TYPES, CellProblem
from app.worker.jobs import IMPORT_TABLE_FILE, ImportTableFile

logger = logging.getLogger(__name__)

PART_BYTES = 8 * 1024 * 1024
"""How long every part of an uploaded file is but the last: under any proxy's body limit."""

WINDOW_BYTES = 512 * 1024
"""How much of the file one transaction reads; a row longer than a window widens it."""

MAX_WINDOW_BYTES = 4 * 1024 * 1024
"""The widest window: a row longer than this is longer than any record may be."""

# `csv` refuses a cell over 131,072 characters unless told otherwise, and one may be
# as long as the widest window - in a column the import skips, too. The limit is the
# process's, so it is only ever raised.
csv.field_size_limit(max(csv.field_size_limit(), MAX_WINDOW_BYTES))

ROWS_PER_STEP = 1_000
"""The most rows one transaction writes, however many a window holds."""
TRANSACTIONS_PER_JOB = 20
"""How many windows one job imports before queuing the next, so a Stop is seen between them."""

KEPT_FAILURES = 100
"""How many refused rows an import keeps with their reason; `refused` counts the rest."""

RECENT_IMPORTS = 5
"""How many of a table's imports its page lists."""

KEPT_ENDED = 20
"""How many of a table's ended imports are kept to be read back; older ones are deleted
as the table takes its next file, so starting and stopping in a loop stores no rows
without bound (#3959 review)."""

UPLOAD_KEPT = timedelta(days=1)
"""How long an upload left unfinished keeps its parts before the sweep ends it."""

RUNNING_STALLED = timedelta(hours=6)
"""How long a running import may go without a batch before the sweep calls it failed."""

SWEPT_PER_TICK = 100

_BOM = b"\xef\xbb\xbf"
_TRUE = frozenset({"true", "yes", "y", "1"})
_FALSE = frozenset({"false", "no", "n", "0"})
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
_LISTS = frozenset({"multi_select", "multi_user", "multi_agent", "link"})
_DATE_ONLY = re.compile(r"\d{4}-?\d{2}-?\d{2}")


def parts_prefix(organization_id: UUID, import_id: UUID) -> str:
    """Where an import's parts are stored: under the tenant's media, which its purge removes."""
    return f"media/{organization_id}/table-imports/{import_id}/"


def part_path(organization_id: UUID, import_id: UUID, index: int) -> str:
    return f"{parts_prefix(organization_id, import_id)}{index:06d}"


def _number(text: str) -> float:
    try:
        number = float(text.replace(",", "."))
    except ValueError:
        raise CellProblem("Expected a number") from None
    if not math.isfinite(number):
        raise CellProblem("Expected a number")
    return number


def _option(column: ColumnDef, name: str) -> str:
    """A live option by its id, its exact label, or its one label matching ignoring case."""
    try:
        option = match_option(column, name)
    except AmbiguousOptionError as problem:
        raise CellProblem(str(problem)) from None
    if option is None or option.archived:
        raise CellProblem("That is not one of the column's options")
    return str(option.id)


def csv_cell(column: ColumnDef, raw: str, *, zone: tzinfo = UTC) -> CellValue:
    """One CSV cell as the value `column` stores, or :class:`CellProblem` saying why not.

    The shape the console's import gives a cell; the column's validator still decides
    whether the value fits. A timestamp without an offset is read in `zone`, the
    importer's own, as the browser's `Date.parse` reads it; a date alone is midnight UTC.
    """
    text = raw[1:] if raw.startswith("'") else raw
    trimmed = text.strip()
    if not trimmed:
        return None
    kind = column.type
    if kind in READ_ONLY_TYPES:
        raise CellProblem("The column is worked out, not written")
    if kind in ("number", "integer", "rating"):
        number = _number(trimmed)
        if kind == "number":
            return int(number) if number.is_integer() and abs(number) < 2**53 else number
        if not number.is_integer():
            raise CellProblem("Expected a whole number")
        if kind == "rating" and not 1 <= number <= MAX_RATING:
            raise CellProblem(f"Expected a rating from 1 to {MAX_RATING}")
        return int(number)
    if kind == "boolean":
        word = trimmed.lower()
        if word in _TRUE:
            return True
        if word in _FALSE:
            return False
        raise CellProblem("Expected yes or no")
    if kind == "datetime":
        try:
            when = datetime.fromisoformat(trimmed)
        except ValueError:
            raise CellProblem("Expected an ISO 8601 timestamp") from None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC if _DATE_ONLY.fullmatch(trimmed) else zone)
        return when.astimezone(UTC).isoformat()
    if kind == "single_select":
        return _option(column, trimmed)
    if kind in _LISTS:
        parts = [part.strip() for part in trimmed.split(";") if part.strip()]
        if kind in OPTION_TYPES:
            return [_option(column, part) for part in parts]
        if not all(_UUID.fullmatch(part) for part in parts):
            raise CellProblem("Expected ids separated by ;")
        return parts
    if kind in ("email", "url", "phone", "date"):
        return trimmed
    return text


@dataclass
class _Plan:
    """Where each of the file's columns goes, read against the table's current columns."""

    zone: tzinfo
    columns: list[tuple[int, ColumnDef]] = field(default_factory=list)
    external_id: int | None = None

    def record(self, row: list[str]) -> RecordCreate:
        """The row as a record, raising :class:`CellProblem` with the column named."""
        values: dict[str, CellValue] = {}
        for at, column in self.columns:
            try:
                value = csv_cell(column, row[at] if at < len(row) else "", zone=self.zone)
            except CellProblem as problem:
                raise CellProblem(f"{column.label}: {problem}") from None
            if value is not None:
                values[str(column.id)] = value
        external_id = None
        if self.external_id is not None and self.external_id < len(row):
            external_id = row[self.external_id].strip() or None
        try:
            return RecordCreate(external_id=external_id, values=values)
        except PydanticValidationError as invalid:
            first = invalid.errors()[0]
            raise CellProblem(
                f"{'.'.join(str(at) for at in first['loc'])}: {first['msg']}"
            ) from None


def _targets(mapping: list[str | None], columns: list[ColumnDef]) -> dict[str, str]:
    """Each column the file goes to, by id, with its type as it is now."""
    by_id = {str(column.id): column for column in columns}
    return {
        target: by_id[target].type
        for target in mapping
        if target is not None and target != IMPORT_EXTERNAL_ID and target in by_id
    }


def _plan(mapping: list[str | None], columns: list[ColumnDef], zone: tzinfo) -> _Plan | None:
    """The file's columns against the table's; `None` when one it goes to is gone.

    Built afresh for every window, it once skipped a column archived meanwhile: a
    row kept its other values and counted as written while that one was dropped
    unseen (#3959 review). The caller compares types with the import's start.
    """
    live = {str(column.id): column for column in columns if not column.archived}
    plan = _Plan(zone)
    for at, target in enumerate(mapping):
        if target == IMPORT_EXTERNAL_ID:
            plan.external_id = at
        elif target is not None:
            if target not in live:
                return None
            plan.columns.append((at, live[target]))
    return plan


# A line's end, as the browser's parser reads them: `\r\n`, `\n` or a lone `\r`.
_LINE_END = re.compile(rb"\r\n|\r|\n")


def _lines(window: bytes) -> tuple[list[bytes], bytes]:
    """Each line in `window` with its end, and what follows the last end.

    One pass over the ends: matching whole lines instead rescans a long line with
    no end from every byte of it, which on a 512 KiB window stalls the worker.
    """
    lines: list[bytes] = []
    start = 0
    for end in _LINE_END.finditer(window):
        lines.append(window[start : end.end()])
        start = end.end()
    return lines, window[start:]


class _Incomplete(Exception):
    """The window ended inside a row: the row is read again with the next window."""


def _rows(
    window: bytes, *, delimiter: str, at_end: bool
) -> tuple[list[tuple[list[str], int]], str | None]:
    """Each complete row in `window` with the byte, within it, the row ends at; and, when
    the rows stop at one that cannot be read, why.

    `csv` asks for a line only when the row it is reading needs one, so the bytes
    handed out when it yields a row are exactly that row's. A window that does not
    reach the end of the file holds a last line cut short, which is never handed out.
    """
    lines, rest = _lines(window)
    if at_end:
        if rest:
            lines.append(rest)
    elif not rest and lines and lines[-1].endswith(b"\r"):
        # A `\r` on the window's edge may be the first half of a `\r\n`.
        lines.pop()
    consumed = 0
    problem: str | None = None

    def feed() -> Iterator[str]:
        nonlocal consumed, problem
        for line in lines:
            try:
                text = line.decode("utf-8")
            except UnicodeDecodeError:
                problem = "is not UTF-8 text"
                raise _Incomplete from None
            consumed += len(line)
            yield text
        if not at_end:
            raise _Incomplete

    rows: list[tuple[list[str], int]] = []
    try:
        for row in csv.reader(feed(), delimiter=delimiter):
            rows.append((row, consumed))
    except _Incomplete:
        pass
    except csv.Error as error:
        problem = f"is not CSV: {error}"
    return rows, problem


def project_csv_page(
    data: bytes, delimiter: str, offset: int, limit: int
) -> tuple[str, list[str], list[list[str]], bool]:
    """Read an Outlook-style export without sending its records to the model.

    Offsets count nonempty CSV records, including quoted multiline records once.
    A zero limit reads just the header. The digest binds the mapping and every
    continuation to the same original, even if a file is replaced in the project.
    """
    if len(data) > settings.TABLES_MAX_IMPORT_BYTES:
        raise BadRequestError(message="The file is larger than an import takes")
    try:
        with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            header = next(reader, [])
            if not header or len(header) > MAX_IMPORT_COLUMNS or any(len(h) > 255 for h in header):
                raise BadRequestError(message="Choose a CSV with a valid header")
            rows: list[list[str]] = []
            more = False
            if limit:
                for index, row in enumerate(r for r in reader if any(c.strip() for c in r)):
                    if index < offset:
                        continue
                    if len(rows) == limit:
                        more = True
                        break
                    if len(row) != len(header):
                        raise BadRequestError(
                            message=f"Record {index + 1} does not match the CSV header"
                        )
                    rows.append(row)
    except UnicodeDecodeError as exc:
        raise BadRequestError(message="The file must be valid UTF-8 CSV") from exc
    except csv.Error as exc:
        raise BadRequestError(message="Check the CSV delimiter, quoting and field lengths") from exc
    return hashlib.sha256(data).hexdigest(), header, rows, more


def project_csv_metadata(data: bytes, delimiter: str | None) -> dict[str, JsonValue]:
    """Describe the exact bytes that an approved batch can import without returning rows."""
    if delimiter is None:
        # Inspect only the bounded header. Quoted cells may contain other separators.
        with io.BytesIO(data) as stream:
            sample = stream.readline(65536).decode("utf-8-sig", errors="replace")
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
        except csv.Error:
            # A single column has no separator. Strict parsing still validates the header.
            delimiter = ","
    digest, header, _, _ = project_csv_page(data, delimiter, 0, 0)
    return {
        "sha256": digest,
        "size_bytes": len(data),
        "delimiter": delimiter,
        "untrusted": {"columns": list(header)},
    }


def project_csv_records(
    rows: list[list[str]],
    mapping: list[str | None],
    columns: list[ColumnDef],
    offset: int,
    external_id_from: UUID | None = None,
) -> list[RecordCreate]:
    """Apply the same writable columns and conversion rules as a background import."""
    ImportOperations._check_mapping(mapping, columns)
    missing = [
        str(column.id)
        for column in columns
        if not column.archived
        and column.type not in READ_ONLY_TYPES
        and not column.nullable
        and column.default is None
        and str(column.id) not in mapping
    ]
    if missing:
        raise BadRequestError(
            message=(
                f"Map required table column IDs: {', '.join(missing)}. "
                "external_id alone leaves the column empty. Use its ID in mapping and external_id_from."
            )
        )
    plan = _plan(mapping, columns, UTC)
    assert plan is not None  # The mapping was checked against these exact columns above.
    if external_id_from is not None:
        if plan.external_id is not None or str(external_id_from) not in mapping:
            raise BadRequestError(
                message="Use one mapped column ID for external_id_from and omit external_id from mapping"
            )
        plan.external_id = mapping.index(str(external_id_from))
    records: list[RecordCreate] = []
    for index, row in enumerate(rows, start=offset + 1):
        if (
            external_id_from is not None
            and plan.external_id is not None
            and not row[plan.external_id].strip()
        ):
            raise BadRequestError(message=f"Record {index} has an empty external ID")
        try:
            records.append(plan.record(row))
        except CellProblem as exc:
            raise BadRequestError(message=f"Record {index} cannot be imported: {exc}") from exc
    return records


async def _read(storage: BaseFileStorage, row: TableImport, start: int, length: int) -> bytes:
    """`length` bytes of the uploaded file from `start`, across its parts."""
    end = min(start + length, row.size_bytes)
    out = bytearray()
    position = start
    while position < end:
        index, within = divmod(position, row.part_bytes)
        upto = min(end, (index + 1) * row.part_bytes)
        path = part_path(row.organization_id, row.id, index)
        async for chunk in await storage.open_range(path, within, within + upto - position - 1):
            out += chunk
        position = upto
    return bytes(out)


def _as_read(row: TableImport) -> ImportRead:
    return ImportRead(
        id=row.id,
        table_id=row.table_id,
        created_by=row.created_by,
        file_name=row.file_name,
        size_bytes=row.size_bytes,
        received_bytes=row.received_bytes,
        part_bytes=row.part_bytes,
        state=ImportState(row.state),
        stop_reason=None if row.stop_reason is None else ImportStop(row.stop_reason),
        offset=row.offset,
        rows=max(row.rows_read - 1, 0),
        created=row.created,
        updated=row.updated,
        refused=row.refused,
        failures=[ImportFailure.model_validate(failure) for failure in row.failures],
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


def _end(row: TableImport, now: datetime, reason: ImportStop | None = None) -> None:
    row.state = (ImportState.DONE if reason is None else ImportState.STOPPED).value
    row.stop_reason = None if reason is None else reason.value
    row.finished_at = now


async def _queue(db: AsyncSession, row: TableImport) -> None:
    key = f"import-table-file:{row.id}"
    await enqueue(
        db,
        IMPORT_TABLE_FILE,
        ImportTableFile(organization_id=row.organization_id, import_id=row.id),
        organization_id=row.organization_id,
        dedupe_key=key,
        concurrency_key=key,
    )


class ImportOperations(Operations):
    """Starting, uploading, watching and stopping a table's background imports."""

    async def list_imports(self, ctx: Principal, table_id: UUID) -> TableImports:
        """The table's latest imports, and how many more records it holds."""
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        limit = settings.TABLES_MAX_RECORDS_PER_TABLE
        rows = await table_import_repo.recent(
            self.db, organization_id=ctx.organization_id, table_id=table.id, limit=RECENT_IMPORTS
        )
        held = await virtual_table_repo.count_records_up_to(
            self.db, table_id=table.id, organization_id=ctx.organization_id, ceiling=limit
        )
        return TableImports(
            imports=[_as_read(row) for row in rows],
            records=held,
            record_limit=limit,
            max_bytes=settings.TABLES_MAX_IMPORT_BYTES,
            part_bytes=PART_BYTES,
        )

    async def start_import(
        self, ctx: Principal, table_id: UUID, data: ImportCreate
    ) -> ImportRead:
        """Open an import for the parts of a file to follow.

        Raises:
            BadRequestError: The file is too large, the mapping names no column, a column
                twice or one that cannot be written, or the caller is not a member.
            ConflictError: The table already has an import uploading or running, or the
                parts of its last one could not be removed yet.
            QuotaExceededError: The table is already full, or the organization's
                imports already hold as much file storage as they may.
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, lock=True)
        self._ensure_live(table)
        runner = runner_for(ctx)
        if runner is None:
            raise BadRequestError(message="An import runs as a member: start it as one")
        if data.size_bytes > settings.TABLES_MAX_IMPORT_BYTES:
            raise BadRequestError(
                message="The file is larger than an import takes",
                details={"max_bytes": settings.TABLES_MAX_IMPORT_BYTES},
            )
        columns = await self._columns(table)
        self._check_mapping(data.mapping, columns)
        if await table_import_repo.unfinished(
            self.db, organization_id=ctx.organization_id, table_id=table.id
        ):
            raise ConflictError(message="The table is already importing a file")
        await self._clear_ended(table)
        await quotas.enforce_staged_import_bytes(self.db, ctx, table, data.size_bytes)
        # A full table still takes updates; each row that would add a record meets
        # the record quota when it is written.
        if not data.update_existing:
            await quotas.enforce_record_count(self.db, ctx, table)
        row = await table_import_repo.add(
            self.db,
            TableImport(
                organization_id=ctx.organization_id,
                table_id=table.id,
                created_by=runner.user_id,
                api_key_id=runner.api_key_id,
                file_name=data.file_name,
                size_bytes=data.size_bytes,
                received_bytes=0,
                part_bytes=PART_BYTES,
                delimiter=data.delimiter,
                mapping=data.mapping,
                targets=_targets(data.mapping, columns),
                update_existing=data.update_existing,
                time_zone=data.time_zone,
                state=ImportState.UPLOADING.value,
                offset=0,
                rows_read=0,
                created=0,
                updated=0,
                refused=0,
                failures=[],
                stored=True,
            ),
        )
        return _as_read(row)

    async def _clear_ended(self, table: VirtualTable) -> None:
        """Remove the parts the table's ended imports still hold before taking another file.

        A stopped upload keeps its parts until the sweep, which takes a bounded number an
        hour; without this, starting and stopping in a loop stored parts faster than they
        were removed. Cleared here, a table never holds more than one file's parts, and
        no more than `KEPT_ENDED` ended imports.
        """
        storage = get_file_storage()
        for ended in await table_import_repo.ended_with_parts_of(
            self.db, organization_id=table.organization_id, table_id=table.id
        ):
            try:
                await storage.delete_prefix(parts_prefix(ended.organization_id, ended.id))
            except Exception as exc:
                logger.warning(
                    "Could not remove the parts of table import %s", ended.id, exc_info=True
                )
                raise ConflictError(
                    message="The table's last file is still being removed: try again shortly",
                    details={"import_id": str(ended.id)},
                ) from exc
            ended.stored = False
        await self.db.flush()
        await table_import_repo.forget_ended_beyond(
            self.db, organization_id=table.organization_id, table_id=table.id, keep=KEPT_ENDED
        )

    @staticmethod
    def _check_mapping(mapping: list[str | None], columns: list[ColumnDef]) -> None:
        writable = {
            str(column.id)
            for column in columns
            if not column.archived and column.type not in READ_ONLY_TYPES
        }
        named = [target for target in mapping if target is not None]
        if not named:
            raise BadRequestError(message="Choose at least one column to import")
        if len(named) != len(set(named)):
            raise BadRequestError(message="Two of the file's columns go to the same column")
        unknown = [t for t in named if t != IMPORT_EXTERNAL_ID and t not in writable]
        if unknown:
            raise BadRequestError(
                message="A column the file goes to is not one this table can write",
                details={"columns": unknown},
            )

    async def _own(
        self, ctx: Principal, table_id: UUID, import_id: UUID, perm: Perm
    ) -> tuple[VirtualTable, TableImport]:
        table = await self._load_table(ctx, table_id, perm)
        row = await table_import_repo.get(
            self.db,
            import_id,
            organization_id=ctx.organization_id,
            for_update=perm is Perm.TABLES_EDIT,
        )
        if row is None or row.table_id != table.id:
            raise NotFoundError(message="Import not found", details={"import_id": str(import_id)})
        return table, row

    async def get_import(self, ctx: Principal, table_id: UUID, import_id: UUID) -> ImportRead:
        _, row = await self._own(ctx, table_id, import_id, Perm.TABLES_VIEW)
        return _as_read(row)

    async def upload_import_part(
        self,
        ctx: Principal,
        table_id: UUID,
        import_id: UUID,
        index: int,
        read_part: Callable[[int], Awaitable[bytes]],
    ) -> ImportRead:
        """Store the file's next part; the last one starts the import.

        A part already received is answered with the import as it stands, so a part
        sent again after its answer was lost changes nothing. `read_part(limit)` reads
        the part's bytes, refusing past `limit`; it is called only once the caller may
        upload this part and its length is known, so a stranger's request is refused
        before its body is read (#3959 review).

        Raises:
            NotFoundError: No such import, or not the caller's to upload: started by
                another member, or by the same member under another key or none.
            ConflictError: The import is no longer uploading, or the part is not the next.
            BadRequestError: The part is not as long as its place in the file says.
        """
        _, row = await self._own(ctx, table_id, import_id, Perm.TABLES_EDIT)
        # The same member with the same key, or none on both sides: the last part
        # queues the import as whoever started it, so a narrower key of the same
        # member must not hand the file to a broader one's scopes.
        if row.created_by != ctx.user_id or row.api_key_id != ctx.api_key_id:
            raise NotFoundError(message="Import not found", details={"import_id": str(import_id)})
        expected = row.received_bytes // row.part_bytes
        if index < expected or (index == expected and row.state != ImportState.UPLOADING.value):
            return _as_read(row)
        if row.state != ImportState.UPLOADING.value:
            raise ConflictError(message="The import is no longer taking parts")
        if index > expected:
            raise ConflictError(
                message="Send the file's parts in order",
                details={"expected_index": expected},
            )
        length = min(row.part_bytes, row.size_bytes - row.received_bytes)
        data = await read_part(length)
        if len(data) != length:
            raise BadRequestError(
                message="The part is not as long as its place in the file",
                details={"expected_bytes": length},
            )
        await get_file_storage().save_at(part_path(row.organization_id, row.id, index), data)
        row.received_bytes += length
        if row.received_bytes == row.size_bytes:
            row.state = ImportState.RUNNING.value
            row.as_of = await virtual_table_repo.database_time(self.db)
            await _queue(self.db, row)
        await self.db.flush()
        return _as_read(row)

    async def stop_import(self, ctx: Principal, table_id: UUID, import_id: UUID) -> ImportRead:
        """Stop an import: the rows it wrote stay, the rest of the file is not read.

        Its parts are removed by the next sweep, or before the table's next import.
        """
        _, row = await self._own(ctx, table_id, import_id, Perm.TABLES_EDIT)
        if row.state in (ImportState.UPLOADING.value, ImportState.RUNNING.value):
            _end(row, await virtual_table_repo.database_time(self.db), ImportStop.ASKED)
            await self.db.flush()
        return _as_read(row)


@dataclass(frozen=True)
class _Window:
    rows: list[tuple[list[str], int]]
    start: int
    # The file ends with the last of `rows`.
    at_end: bool
    # Why the row after the last of `rows` cannot be read, when it cannot.
    problem: str | None = None


class TableImporter(RecordOperations):
    """The worker's side: read the next window of an import's file and write its rows."""

    async def step(self, payload: ImportTableFile) -> bool:
        """Import the rows of one window; whether the import has more to read.

        Ends the import when the file does, or when it can go no further.
        """
        row = await table_import_repo.get(
            self.db, payload.import_id, organization_id=payload.organization_id, for_update=True
        )
        if row is None or row.state != ImportState.RUNNING.value:
            return False
        now = await virtual_table_repo.database_time(self.db)
        ctx = (
            None
            if row.created_by is None
            else await runner_context(
                self.db, row.organization_id, Runner(row.created_by, row.api_key_id)
            )
        )
        table = None if ctx is None else await self._reachable(ctx, row.table_id)
        if ctx is None or table is None:
            _end(row, now, ImportStop.ACCESS)
            return False
        window = await self._window(row)
        if window is None:
            return self._unreadable(row, now, "is longer than a row may be")
        if window.problem is not None and not window.rows:
            return self._unreadable(row, now, window.problem)
        columns = await self._columns(table)
        plan = _plan(row.mapping, columns, ZoneInfo(row.time_zone))
        if plan is None or _targets(row.mapping, columns) != row.targets:
            # Stopped where the last written row ended: nothing of this window is
            # written, and the rows before it say how far the file got.
            _end(row, now, ImportStop.CHANGED)
            return False
        # Bounded by rows as well as bytes: a window of narrow rows could otherwise
        # hold tens of thousands, all written while this transaction holds the
        # table's write lock (#3959 review).
        rows = window.rows[:ROWS_PER_STEP]
        at_end = window.at_end and len(rows) == len(window.rows)
        pending: list[tuple[int, RecordCreate]] = []
        for cells, _ in rows:
            row.rows_read += 1
            if row.rows_read == 1 or not any(cell.strip() for cell in cells):
                continue
            try:
                pending.append((row.rows_read, plan.record(cells)))
            except CellProblem as problem:
                self._refuse(row, row.rows_read, str(problem))
        full = False
        for start in range(0, len(pending), MAX_BATCH):
            batch = pending[start : start + MAX_BATCH]
            try:
                result = await self.create_records(
                    ctx,
                    row.table_id,
                    RecordBatchCreate(
                        records=[record for _, record in batch],
                        update_existing=row.update_existing,
                        as_of=row.as_of,
                    ),
                )
            except NotFoundError, TableArchivedError:
                _end(row, now, ImportStop.ACCESS)
                return False
            row.created += result.created
            row.updated += result.updated
            for failure in result.failed:
                if failure.code == QuotaExceededError.code and (failure.details or {}).get(
                    "quota"
                ) in ("records", "storage_bytes"):
                    full = True
                    break
                self._refuse(row, batch[failure.index][0], failure.message)
            if full:
                break
        if full:
            _end(row, now, ImportStop.LIMIT)
            return False
        if at_end:
            row.offset = row.size_bytes
            _end(row, now)
            return False
        row.offset = window.start + rows[-1][1]
        return True

    async def _reachable(self, ctx: Principal, table_id: UUID) -> VirtualTable | None:
        try:
            table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, share=True)
        except NotFoundError:
            return None
        return None if table.archived_at is not None else table

    async def _window(self, row: TableImport) -> _Window | None:
        """The complete rows from the import's offset; `None` when one outgrows every window.

        The file's byte-order mark, if it has one, is skipped with its header.
        """
        storage = get_file_storage()
        start = row.offset
        if start == 0 and await _read(storage, row, 0, len(_BOM)) == _BOM:
            start = len(_BOM)
        width = WINDOW_BYTES
        while True:
            data = await _read(storage, row, start, width)
            at_end = start + len(data) >= row.size_bytes
            rows, problem = _rows(data, delimiter=row.delimiter, at_end=at_end)
            if rows or at_end or problem is not None:
                return _Window(rows, start, at_end and problem is None, problem)
            if width >= MAX_WINDOW_BYTES:
                return None
            width *= 2

    @staticmethod
    def _refuse(row: TableImport, line: int, message: str) -> None:
        row.refused += 1
        if len(row.failures) < KEPT_FAILURES:
            row.failures = [*row.failures, {"line": line, "message": message}]

    @staticmethod
    def _unreadable(row: TableImport, now: datetime, problem: str) -> bool:
        TableImporter._refuse(row, row.rows_read + 1, f"The row {problem}")
        _end(row, now, ImportStop.UNREADABLE)
        return False

    async def continue_later(self, payload: ImportTableFile) -> None:
        """Queue the next windows of an import still running."""
        row = await table_import_repo.get(
            self.db, payload.import_id, organization_id=payload.organization_id
        )
        if row is not None and row.state == ImportState.RUNNING.value:
            await _queue(self.db, row)


async def _discard(organization_id: UUID, import_id: UUID) -> None:
    """Remove an ended import's parts, and note that they are gone."""
    try:
        await get_file_storage().delete_prefix(parts_prefix(organization_id, import_id))
    except Exception:
        # The parts stay marked stored, so the next sweep tries again.
        logger.warning("Could not remove the parts of table import %s", import_id, exc_info=True)
        return
    async with get_worker_db_context() as db:
        row = await table_import_repo.get(db, import_id, organization_id=organization_id)
        if row is not None:
            row.stored = False


async def import_file(payload: ImportTableFile) -> None:
    """Import up to `TRANSACTIONS_PER_JOB` windows of the file, each in its own transaction,
    then queue the next job if the file goes on; once it ends, remove its parts."""
    for _ in range(TRANSACTIONS_PER_JOB):
        async with get_worker_db_context() as db:
            more = await TableImporter(db).step(payload)
        if not more:
            await _discard(payload.organization_id, payload.import_id)
            return
    async with get_worker_db_context() as db:
        await TableImporter(db).continue_later(payload)


async def sweep_imports() -> None:
    """End uploads left unfinished and imports that stopped moving; remove ended parts."""
    ended: list[tuple[UUID, UUID]] = []
    async with get_worker_db_context() as db:
        now = await virtual_table_repo.database_time(db)
        for state, after, reason in (
            (ImportState.UPLOADING, UPLOAD_KEPT, ImportStop.EXPIRED),
            (ImportState.RUNNING, RUNNING_STALLED, ImportStop.FAILED),
        ):
            for row in await table_import_repo.stale(
                db, state=state, before=now - after, limit=SWEPT_PER_TICK
            ):
                _end(row, now, reason)
        for row in await table_import_repo.ended_with_parts(db, limit=SWEPT_PER_TICK):
            ended.append((row.organization_id, row.id))
    for organization_id, import_id in ended:
        await _discard(organization_id, import_id)
