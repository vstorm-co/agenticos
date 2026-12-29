"""A record's history as the record page reads it, and restoring an earlier revision (#3900).

A restore is an ordinary update: it names the revision the caller read, goes through
the same checks and quotas, and writes a new revision in the restorer's name. The
values it sends are the record's present ones with every later change undone, which
the history can rebuild only while it holds each of those changes: once retention
has removed one, the revisions before it cannot be restored.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from app.core.exceptions import BadRequestError, NotFoundError
from app.services.authz.types import Principal
from app.core.permissions import Perm
from app.db.models.virtual_table import (
    VirtualTable,
    VirtualTableRecord,
    VirtualTableRecordHistory,
    VirtualTableSchemaVersion,
)
from app.repositories import table_home as table_home_repo
from app.repositories import virtual_table as virtual_table_repo
from app.schemas.virtual_table import (
    ColumnDef,
    RecordRestore,
    RecordRevisionList,
    RecordRevisionRead,
    RecordSource,
    RecordUpdate,
)
from app.services.virtual_tables.conversions import as_text
from app.services.virtual_tables.records import RecordOperations, RecordWrite
from app.services.virtual_tables.types import READ_ONLY_TYPES

MAX_REVISION_PAGE = 100


def _stored_source(stored: dict[str, Any] | None) -> RecordSource | None:
    if stored is None:
        return None
    try:
        return RecordSource.model_validate(stored)
    except ValidationError:
        return None


def _as_it_read(
    before: dict[str, Any], versions: list[VirtualTableSchemaVersion], at: datetime
) -> dict[str, str]:
    """A type change's old values written out as their old column read them.

    Shown through the column as it is now, a value of the old type reads as empty or
    as an id - "true" in a text column that became a yes/no showed as nothing, when
    it is the value a person needs to recover (#3959 review). Versions and history
    rows are both stamped when written, and a change writes its rows and then its
    version under the table's lock, so the change's own version is the first one
    stamped at or after its rows; the column as it was is the latest version before
    it in which the column had another type.
    """
    known = [version for version in versions if version.created_at < at]
    own = next((version for version in versions if version.created_at >= at), None)
    if own is None:
        return {}
    known.append(own)
    shown: dict[str, str] = {}
    for key, value in before.items():
        defs = [
            next((column for column in version.columns if str(column["id"]) == key), None)
            for version in known
        ]
        now = defs[-1]
        old = next(
            (
                column
                for column in reversed(defs)
                if column is not None and now is not None and column["type"] != now["type"]
            ),
            None,
        )
        if value is None or old is None:
            continue
        try:
            shown[key] = as_text(value, ColumnDef.model_validate(old))
        except ValidationError:
            shown[key] = str(value)
    return shown


class RevisionOperations(RecordOperations):
    """Read a record's changes and put an earlier revision back."""

    async def _record(
        self, ctx: Principal, table: VirtualTable, record_id: UUID
    ) -> VirtualTableRecord:
        record = await virtual_table_repo.get_record(
            self.db, record_id, table_id=table.id, organization_id=ctx.organization_id
        )
        if record is None:
            raise NotFoundError(message="Record not found", details={"record_id": record_id})
        return record

    async def list_revisions(
        self, ctx: Principal, table_id: UUID, record_id: UUID, *, skip: int = 0, limit: int = 50
    ) -> RecordRevisionList:
        """The record's changes, newest first, each with who or what made it."""
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        await self._record(ctx, table, record_id)
        rows = await virtual_table_repo.record_history(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            record_id=record_id,
            skip=skip,
            limit=min(limit, MAX_REVISION_PAGE) + 1,
        )
        page = rows[: min(limit, MAX_REVISION_PAGE)]
        unnamed = {
            row.actor_user_id
            for row in page
            if _stored_source(row.source) is None and row.actor_user_id is not None
        }
        names = await table_home_repo.owner_names(self.db, user_ids=list(unnamed))
        versions = (
            await virtual_table_repo.list_schema_versions(self.db, table_id=table.id)
            if any(row.operation == "retype" for row in page)
            else []
        )
        items = []
        for row in page:
            actor = _stored_source(row.source)
            member = row.actor_user_id
            if actor is None and member is not None and member in names:
                actor = RecordSource(kind="user", id=member, name=names[member])
            before = row.before or {}
            retyped = row.operation == "retype"
            items.append(
                RecordRevisionRead(
                    revision=row.revision,
                    operation="create"
                    if row.operation == "create"
                    else "retype"
                    if retyped
                    else "update",
                    at=row.created_at,
                    actor=actor,
                    before=before,
                    after=row.after or {},
                    before_text=_as_it_read(before, versions, row.created_at) if retyped else {},
                )
            )
        return RecordRevisionList(items=items, has_more=len(rows) > len(page))

    async def _types_since(
        self, ctx: Principal, table_id: UUID, record_id: UUID, written: VirtualTableRecordHistory
    ) -> dict[str, set[str]]:
        """Every type each column has had from the schema in force when `written` was.

        Both are stamped when written, not when their transaction began: a conversion
        that began before an edit but took the table's lock after it reads as later, as
        it was (#3959 review). A version stamped the same instant counts as later too,
        and the doubt refuses a restore rather than putting a value back in a type it
        is not.

        A revision a conversion wrote already holds the converted value of the column
        it rewrote, though it is stamped before the schema the conversion publishes:
        that column's types start at that schema, not the one it replaced. A conversion
        of several columns writes a revision for each, in turn, so the revision of one
        holds the columns converted before it as converted too, and the columns after
        it as they were (#3959 review).
        """
        versions = await virtual_table_repo.list_schema_versions(self.db, table_id=table_id)
        in_force = [v for v in versions if v.created_at < written.created_at][-1:]
        types: dict[str, set[str]] = {}
        for version in in_force:
            converted: set[str] = set()
            if written.operation == "retype":
                earlier = await virtual_table_repo.conversion_revisions(
                    self.db,
                    organization_id=ctx.organization_id,
                    table_id=table_id,
                    record_id=record_id,
                    before_revision=written.revision,
                    since=version.created_at,
                )
                for row in (written, *earlier):
                    converted |= {*(row.before or {}), *(row.after or {})}
            for column in version.columns:
                if str(column["id"]) not in converted:
                    types.setdefault(str(column["id"]), set()).add(str(column["type"]))
        for version in (v for v in versions if v.created_at >= written.created_at):
            for column in version.columns:
                types.setdefault(str(column["id"]), set()).add(str(column["type"]))
        return types

    async def restore_revision(
        self,
        ctx: Principal,
        table_id: UUID,
        record_id: UUID,
        revision: int,
        data: RecordRestore,
    ) -> RecordWrite:
        """Put the record's cells back as they were at `revision`, as a new revision.

        Only live columns that hold data are restored: a computed or archived column
        keeps what it has now.

        Raises:
            RevisionConflictError: The record moved past `expected_revision`.
            BadRequestError: `revision` is not an earlier one, the history no longer
                holds it and every change since it, or a column it would restore
                changed type since.
        """
        # Shared from the first read: a type change committing between the check of
        # the column types below and the write would let an old option id into a
        # column that now takes it as text, its empty cell leaving the revision alone.
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, share=True)
        record = await self._record(ctx, table, record_id)
        self._check_revision(record, data.expected_revision)
        if revision >= record.revision:
            raise BadRequestError(
                message="Choose a revision earlier than the current one",
                details={"revision": revision, "current_revision": record.revision},
            )
        history = await virtual_table_repo.record_history(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            record_id=record.id,
            after_revision=revision - 1,
        )
        if [row.revision for row in history] != list(range(record.revision, revision - 1, -1)):
            raise BadRequestError(
                message="The record's history no longer reaches that revision",
                details={"revision": revision},
            )
        columns = await self._columns(table)
        restorable = {
            str(column.id): column
            for column in columns
            if not column.archived and column.type not in READ_ONLY_TYPES
        }
        *later, written = history
        values = dict(record.values)
        for row in later:
            before = row.before or {}
            for key in {*before, *(row.after or {})}:
                if key in before:
                    values[key] = before[key]
                else:
                    values.pop(key, None)
        changes = {
            key: values.get(key) for key in restorable if values.get(key) != record.values.get(key)
        }
        # What a cell held before its column changed type is in the old type, and an
        # option's id put back into a text column reads as the id. The schema says so
        # even where the change rewrote nothing here, the cell then being empty; a
        # retyped column whose cell the restore leaves as it is stops nothing.
        since = await self._types_since(ctx, table.id, record.id, written)
        retyped = [restorable[key].label for key in changes if len(since.get(key, ())) > 1]
        if retyped:
            raise BadRequestError(
                message="A column changed type since that revision, so it cannot be put back",
                details={"revision": revision, "columns": retyped},
            )
        return await self.update_record(
            ctx,
            table.id,
            record.id,
            RecordUpdate(expected_revision=data.expected_revision, values=changes),
        )
