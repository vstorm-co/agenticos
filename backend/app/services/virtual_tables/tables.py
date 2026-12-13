"""Tables and their schemas: create, list, describe, rename, archive, restore, change columns."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from app.core.permissions import AuthContext, Perm
from app.db.locks import LockScope, hold_subject
from app.db.models.resource_grant import GrantLevel
from app.db.models.virtual_table import VirtualTable
from app.db.updates import writable
from app.repositories import table_home as table_home_repo
from app.repositories import table_view_repo, virtual_table_repo
from app.schemas.virtual_table import (
    MAX_LABEL,
    MAX_OPTIONS,
    CellValue,
    ColumnDef,
    ColumnTypeName,
    ConversionExample,
    OperationKey,
    OptionDef,
    PageHit,
    PageSearch,
    RecordActivity,
    SchemaPreview,
    SchemaUpdate,
    SchemaVersionList,
    SchemaVersionRead,
    TableActivity,
    TableCreate,
    TableList,
    TableListItem,
    TableRead,
    TableScope,
    TableScopeCounts,
    TableSort,
    TableSummary,
    TableUpdate,
    TypeChangePreview,
)
from app.services.access import TABLE, accessible_ids, visible_resource_ids
from app.services.sharing import SharingService
from app.services.task_access import table_audience
from app.services.virtual_tables._base import Operations
from app.services.virtual_tables.conversions import as_text, classify, option_labels
from app.services.virtual_tables.deadline import ReadDeadline
from app.services.virtual_tables.dependencies import find_dependents
from app.services.virtual_tables.exceptions import (
    InvalidSchemaError,
    LossesChangedError,
    SchemaDependencyError,
    SchemaVersionConflictError,
)
from app.services.virtual_tables.fills import stop_changed
from app.services.virtual_tables.home import home_facts
from app.services.virtual_tables.principals import principal_problems
from app.services.virtual_tables.quotas import (
    enforce_storage,
    enforce_table_count,
    lock_storage,
    record_size,
    refuse,
)
from app.services.virtual_tables.receipts import run_once
from app.services.virtual_tables.record_sources import person_source, source_for
from app.services.virtual_tables.schema import build_columns, diff
from app.services.virtual_tables.types import COMPUTED_TYPES, READ_THROUGH_LINK, CellProblem

_OPERATION_KEY = TypeAdapter(OperationKey)


@dataclass(frozen=True)
class TableSource:
    """A table as a page query reads it: its name, whether it is archived, and its columns."""

    id: UUID
    name: str
    archived: bool
    columns: list[ColumnDef]
    """The columns of its current schema version, archived ones included."""


def _checked_key(value: str | None) -> str | None:
    """An operation key held to the limits a route puts on one, for a direct caller."""
    if value is None:
        return None
    try:
        return _OPERATION_KEY.validate_python(value)
    except PydanticValidationError as invalid:
        raise InvalidSchemaError(
            "operation_key", invalid.errors(include_url=False, include_input=False)[0]["msg"]
        ) from None


def _dump(columns: list[ColumnDef]) -> list[dict[str, object]]:
    return [column.model_dump(mode="json") for column in columns]


PAGE_SEARCH_TABLES = 200
"""How many of the caller's most recently changed tables a page search reads."""


def _page_title(columns: Sequence[Mapping[str, object]]) -> str | None:
    """The column a table's pages are titled by, or `None` for a table without pages."""
    live = [column for column in columns if not column.get("archived")]
    if not any(column.get("type") == "rich_text" for column in live):
        return None
    return next((str(column["id"]) for column in live if column.get("type") == "text"), None)


def _activity(
    row: virtual_table_repo.RecentRecord, table: str, columns: list[ColumnDef], user_id: UUID
) -> RecordActivity:
    record = row.record
    title = status = date = None
    assigned = False
    for column in columns:
        value: object = record.values.get(str(column.id))
        if column.archived or value is None:
            continue
        if (column.type == "user" and value == str(user_id)) or (
            column.type == "multi_user" and isinstance(value, list) and str(user_id) in value
        ):
            assigned = True
        if not isinstance(value, str):
            continue
        if column.type == "text" and title is None:
            title = value[:2000]
        if column.type in ("date", "datetime") and date is None:
            date = value
        if column.type == "single_select" and status is None:
            status = next((opt.label for opt in column.options if str(opt.id) == value), None)
    source = record.updated_source if record.updated_at else record.created_source
    kind = source.get("kind") if source else None
    return RecordActivity(
        table_id=record.table_id,
        table=table,
        id=record.id,
        revision=record.revision,
        title=title,
        status=status,
        date=date,
        assigned=assigned,
        mine=assigned or record.created_by == user_id or row.participated,
        mentioned=row.mentioned,
        discussed=row.discussed,
        stalled=row.stalled,
        changed_at=row.changed_at,
        source=kind if kind in ("user", "agent", "workflow", "api", "system") else None,
    )


class TableOperations(Operations):
    """Everything about a table that is not one of its records."""

    async def create_table(
        self, ctx: AuthContext, data: TableCreate, *, operation_key: str | None = None
    ) -> TableRead:
        """Create a table with its first schema version.

        With an `operation_key` a retry returns the table the first call made
        rather than making a second one - what an agent tool call re-sent after a
        timeout, or a workflow step redispatched after a crash, needs. The key is
        the caller's, scoped to them like a record write's, and reusing it with a
        different table is refused.

        Raises:
            AuthorizationError: The caller lacks `tables:create`.
            AlreadyExistsError: A live table already has this name.
            QuotaExceededError: The organization already has as many tables as it may.
            InvalidSchemaError: The columns are inconsistent.
            IdempotencyKeyReuseError: The key was used before for a different table.
        """
        if not ctx.has(Perm.TABLES_CREATE):
            raise AuthorizationError(
                message="You cannot create tables", details={"required": [Perm.TABLES_CREATE.value]}
            )

        async def action() -> TableRead:
            columns = await self._stamp_fills(ctx, build_columns(data.columns, [], initial=True))
            await self._check_references(ctx, columns, [])
            await self._claim_name(ctx, data.name)
            await enforce_table_count(self.db, ctx)
            table = await virtual_table_repo.create_table(
                self.db,
                organization_id=ctx.organization_id,
                owner_user_id=ctx.subject_id,
                name=data.name,
                description=data.description,
                icon=data.icon,
                visibility=data.visibility,
            )
            await virtual_table_repo.add_schema_version(
                self.db,
                table_id=table.id,
                version=1,
                columns=_dump(columns),
                created_by=ctx.subject_id,
            )
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="table.created",
                target_type="table",
                target_id=str(table.id),
                details={"name": table.name, "columns": len(columns)},
            )
            if data.group_ids or data.user_ids:
                await SharingService(self.db).restrict_to(
                    ctx,
                    table,
                    resource_type=TABLE,
                    group_ids=data.group_ids,
                    user_ids=data.user_ids,
                    level=GrantLevel.READ,
                )
            return self._read(table, columns, can_edit=await self._can_edit(ctx, table))

        # Fields a creation leaves unset keep the hash of receipts written before
        # the fields existed - recipients, a template, a sprint board's companion -
        # so a retry across the upgrade replays rather than being refused.
        unset = {
            name
            for name, empty in (
                ("group_ids", not data.group_ids and not data.user_ids),
                ("user_ids", not data.group_ids and not data.user_ids),
                ("template", data.template is None),
                ("companion_name", data.companion_name is None),
            )
            if empty
        }
        created, _replayed = await run_once(
            self.db,
            ctx,
            operation="table.create",
            operation_key=_checked_key(operation_key),
            payload=data.model_dump(mode="json", exclude=unset or None),
            outcome_type=TableRead,
            action=action,
        )
        return created

    async def briefing_activity(
        self,
        ctx: AuthContext,
        *,
        since: datetime,
        muted: set[UUID],
        as_of: datetime,
        record_ids: set[UUID] | None = None,
    ) -> TableActivity:
        """Use the catalog's audience, excluding personal mutes before sampling."""
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=TABLE, perm=Perm.TABLES_VIEW
        )
        managed, excluded = await table_audience(self.db, ctx)
        tables, total = await virtual_table_repo.list_tables_visible(
            self.db,
            where=virtual_table_repo.visible_tables_where(
                organization_id=ctx.organization_id,
                user_id=ctx.subject_id,
                see_all=shared is None,
                shared_ids=shared or [],
                managed_ids=managed,
                excluded_ids=[*excluded, *muted],
                record_ids=record_ids,
            ),
            sort="last_change",
            limit=100,
        )
        names = {table.id: table.name for table in tables}
        rows = await virtual_table_repo.recent_records(
            self.db,
            organization_id=ctx.organization_id,
            table_ids=list(names),
            user_id=ctx.subject_id,
            since=since,
            as_of=as_of,
            record_ids=record_ids,
            limit=51,
        )
        columns = await virtual_table_repo.current_columns(self.db, tables=tables)
        by_table = {
            key: [ColumnDef.model_validate(col) for col in defs] for key, defs in columns.items()
        }
        items = [
            _activity(
                row, names[row.record.table_id], by_table[row.record.table_id], ctx.subject_id
            )
            for row in rows[:50]
        ]
        items.sort(key=lambda item: (not item.mentioned, not item.mine))
        return TableActivity(items=items, complete=len(rows) <= 50 and total == len(tables))

    async def list_tables(
        self,
        ctx: AuthContext,
        *,
        include_archived: bool = False,
        search: str | None = None,
        sort: TableSort = "name",
        scope: TableScope | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> TableList:
        """The tables this caller may see: their own, the org-visible ones and those shared.

        `scope` narrows them to one tab of the Tables home; the counts per tab are
        over the same search and archive filter either way.
        """
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=TABLE, perm=Perm.TABLES_VIEW
        )
        managed, excluded = await table_audience(self.db, ctx)
        where = virtual_table_repo.visible_tables_where(
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            see_all=shared is None,
            shared_ids=shared or [],
            managed_ids=managed,
            excluded_ids=excluded,
            include_archived=include_archived,
            search=search,
        )
        # Grants alone, without the task boards a member reaches by audience:
        # those are the boards' own tabs, not something somebody shared.
        granted = shared or []
        counts = await table_home_repo.scope_counts(
            self.db, where=where, user_id=ctx.subject_id, shared_ids=granted
        )
        if scope is not None:
            where = [
                *where,
                table_home_repo.scope_clause(scope, user_id=ctx.subject_id, shared_ids=granted),
            ]
        items, total = await virtual_table_repo.list_tables_visible(
            self.db, where=where, sort=sort, skip=skip, limit=limit
        )
        summaries = await self._list_items(ctx, items)
        return TableList(
            items=summaries,
            total=total,
            scopes=TableScopeCounts(**{scope.value: count for scope, count in counts.items()}),
        )

    async def search_pages(self, ctx: AuthContext, search: str, *, limit: int) -> PageSearch:
        """Records of the caller's tables whose title contains `search`, newest change first.

        Only a table with a live document column holds pages, and a record's title is
        its first live text column, as the record page names it. The tables searched
        are the caller's visible ones that changed most recently, up to
        `PAGE_SEARCH_TABLES`.
        """
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=TABLE, perm=Perm.TABLES_VIEW
        )
        managed, excluded = await table_audience(self.db, ctx)
        tables, _total = await virtual_table_repo.list_tables_visible(
            self.db,
            where=virtual_table_repo.visible_tables_where(
                organization_id=ctx.organization_id,
                user_id=ctx.subject_id,
                see_all=shared is None,
                shared_ids=shared or [],
                managed_ids=managed,
                excluded_ids=excluded,
            ),
            sort="last_change",
            limit=PAGE_SEARCH_TABLES,
        )
        columns = await virtual_table_repo.current_columns(self.db, tables=tables)
        titles = {
            table.id: title
            for table in tables
            if (title := _page_title(columns.get(table.id, []))) is not None
        }
        found = await virtual_table_repo.search_titles(
            self.db,
            organization_id=ctx.organization_id,
            titles=titles,
            search=search,
            limit=limit + 1,
        )
        names = {table.id: table.name for table in tables}
        return PageSearch(
            items=[
                PageHit(
                    table_id=table_id, table_name=names[table_id], record_id=record_id, title=title
                )
                for table_id, record_id, title in found[:limit]
            ],
            has_more=len(found) > limit,
        )

    async def _list_items(self, ctx: AuthContext, items: list[VirtualTable]) -> list[TableListItem]:
        """A page of tables as the catalog lists them, each fact read for the whole page."""
        # One grant query for the whole page rather than one per row: `_can_edit`
        # is right for a single table, but a page of fifty would cost fifty
        # queries for a caller whose role alone does not already reach
        # `TABLES_EDIT` on every one of them.
        editable = await accessible_ids(self.db, ctx, items, Perm.TABLES_EDIT, resource_type=TABLE)
        # What each holds, the same way: a query for the page, not one per card.
        records = await virtual_table_repo.record_counts(
            self.db, organization_id=ctx.organization_id, table_ids=[item.id for item in items]
        )
        columns = await virtual_table_repo.current_columns(self.db, tables=items)
        facts = await home_facts(self.db, ctx, items)
        return [
            TableListItem.model_validate(
                {
                    **TableSummary.model_validate(item).model_dump(),
                    # An archived table refuses every write regardless of the grant
                    # (`_ensure_live`), so `can_edit` says so - this list is the only
                    # place `include_archived` surfaces one without a caller opening it.
                    "can_edit": item.id in editable and item.archived_at is None,
                    "record_count": records.get(item.id, 0),
                    "column_count": sum(
                        1 for column in columns.get(item.id, []) if not column.get("archived")
                    ),
                    **facts[item.id]._asdict(),
                }
            )
            for item in items
        ]

    async def describe_table(self, ctx: AuthContext, table_id: UUID) -> TableRead:
        """One table with the columns of its current schema."""
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        can_edit = await self._can_edit(ctx, table)
        return self._read(
            table,
            await self._columns(table),
            can_edit=can_edit,
            can_restore=await self._can_restore(ctx, table),
            can_manage=can_edit and await self._manages_board(ctx, table),
        )

    async def table_source(
        self, ctx: AuthContext, table_id: UUID, *, deadline: ReadDeadline | None = None
    ) -> TableSource:
        """The table as a page query reads it, if `ctx` may read it; an archived one too.

        With a `deadline`, each statement is armed with it first.

        Raises:
            NotFoundError: No such table in `ctx`'s organization, or one `ctx` may not read.
            DeadlineReached: Too little of `deadline` is left for the next statement.
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW, deadline=deadline)
        return TableSource(
            id=table.id,
            name=table.name,
            archived=table.archived_at is not None,
            columns=await self._columns(table, deadline=deadline),
        )

    async def list_schema_versions(
        self, ctx: AuthContext, table_id: UUID, *, version: int | None = None
    ) -> SchemaVersionList:
        """Schema history, optionally restricted to one exact version."""
        table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        versions = await virtual_table_repo.list_schema_versions(
            self.db, table_id=table.id, version=version
        )
        return SchemaVersionList(
            items=[SchemaVersionRead.model_validate(version) for version in versions]
        )

    async def update_table(self, ctx: AuthContext, table_id: UUID, data: TableUpdate) -> TableRead:
        """Rename a table or change its description."""
        # Locked, so an archive in flight is waited for and then seen: an unlocked read passes
        # `_ensure_live` on the old row and the update would rename a table archived a moment
        # ago. The row lock comes before the name lock `_claim_name` takes, the same order as
        # every other path that takes both (`create_table` locks no existing row).
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, lock=True)
        self._ensure_live(table)
        await self._ensure_manages_board(ctx, table)
        changes = writable(data, over=VirtualTable)
        if data.default_view_id is not None:
            view = await table_view_repo.get(
                self.db, organization_id=ctx.organization_id, view_id=data.default_view_id
            )
            if view is None or view.table_id != table.id or view.visibility != "shared":
                raise BadRequestError(
                    message="Choose a shared saved view of this table as its default"
                )
        if "name" in changes and changes["name"] != table.name:
            await self._claim_name(ctx, changes["name"])
        table = await virtual_table_repo.update_table(self.db, table=table, update_data=changes)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="table.updated",
            target_type="table",
            target_id=str(table.id),
            details={"fields": sorted(changes)},
        )
        return self._read(table, await self._columns(table), can_edit=True)

    async def archive_table(
        self, ctx: AuthContext, table_id: UUID, *, unchanged_since: datetime | None = None
    ) -> TableRead:
        """Archive a table: its records stay readable and it refuses writes.

        Archiving twice is not an error. A table that workflows, views or triggers
        still depend on is refused, naming them. With `unchanged_since` - an undo of
        a table just made - it is archived only if nothing changed it after that
        moment, checked under the table's lock (#3959 review).

        Raises:
            ConflictError: `unchanged_since` was given and the table's records,
                views or schema changed after it; details say what and who.
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, lock=True)
        await self._ensure_manages_board(ctx, table)
        columns = await self._columns(table)
        # An archived table refuses every write, so neither answer below offers one. The
        # caller passed the edit check `unarchive_table` makes, so both offer the way back.
        if table.archived_at is not None:
            return self._read(table, columns, can_edit=False, can_restore=True)
        if unchanged_since is not None:
            change = await virtual_table_repo.change_since(self.db, table, unchanged_since)
            if change is not None:
                raise ConflictError(
                    message=(
                        "The table changed after it was made; archive it from its page "
                        "if you still mean to"
                    ),
                    details={
                        "changed": change.kind,
                        "changed_by": (
                            None
                            if change.actor_user_id is None
                            else (await person_source(self.db, change.actor_user_id)).name
                        ),
                    },
                )
        await self._refuse_dependents(ctx, table, column_ids=None)
        table = await virtual_table_repo.update_table(
            self.db, table=table, update_data={"archived_at": datetime.now(UTC)}
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="table.archived",
            target_type="table",
            target_id=str(table.id),
        )
        return self._read(table, columns, can_edit=False, can_restore=True)

    async def unarchive_table(self, ctx: AuthContext, table_id: UUID) -> TableRead:
        """Restore an archived table: it takes writes again, under the name it had.

        Asks for the same edit right archiving does. Its records, columns, views and
        history are as archiving left them.

        Raises:
            NotFoundError: The table is out of reach, or this caller may not edit it.
            AuthorizationError: A task board this caller may work on but not restore.
            BadRequestError: The table is not archived.
            AlreadyExistsError: A live table has taken its name since it was archived.
        """
        # The row lock before the name lock, the order `update_table` takes them in.
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, lock=True)
        await self._ensure_manages_board(ctx, table)
        if table.archived_at is None:
            raise BadRequestError(
                message=f"Table '{table.name}' is not archived", details={"table_id": table.id}
            )
        try:
            await self._claim_name(ctx, table.name)
        except AlreadyExistsError:
            # An archived table cannot be renamed, so the name to change is the live one's.
            raise AlreadyExistsError(
                message=f"A table named '{table.name}' already exists. Rename it "
                "before restoring this one.",
                details={"name": table.name},
            ) from None
        table = await virtual_table_repo.update_table(
            self.db, table=table, update_data={"archived_at": None}
        )
        from app.services.task_execution import TaskExecution

        await TaskExecution(self.db).restored_table(table.id, ctx.organization_id)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="table.unarchived",
            target_type="table",
            target_id=str(table.id),
        )
        return self._read(table, await self._columns(table), can_edit=True)

    async def update_schema(
        self, ctx: AuthContext, table_id: UUID, data: SchemaUpdate
    ) -> TableRead:
        """Append the next schema version.

        A submission that builds to exactly the current columns changes nothing: no version
        is appended and the current table is returned. A stale `expected_version` is still a
        conflict, because it is checked first.

        Records are not rewritten, except for a column whose type changed: each record
        whose value reads differently in the new type takes the converted value, a new
        revision and a history entry for that cell, and no trigger hears of it. Otherwise
        each keeps the version it was written under and is read through the current
        columns, so a column added later is simply empty on older records.

        Raises:
            SchemaVersionConflictError: `expected_version` is not the current one.
            InvalidSchemaError: The columns are inconsistent, or a column that already
                has empty cells was made required.
            SchemaDependencyError: Something depends on a column this archives.
            QuotaExceededError: The values a type change rewrites, with their history,
                would take the organization past its table storage.
            AuthorizationError: A task board this caller may work on but not reshape.
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT, lock=True)
        self._ensure_live(table)
        await self._ensure_manages_board(ctx, table)
        if data.expected_version != table.schema_version:
            raise SchemaVersionConflictError(
                expected_version=data.expected_version, current_version=table.schema_version
            )
        previous = await self._columns(table)
        built = build_columns(data.columns, previous)
        columns = await self._stamp_fills(ctx, built)
        from app.services.tasks import TaskLifecycle

        await TaskLifecycle(self.db).protect_schema(ctx, table_id, columns)
        if columns == previous:
            # Identical to what the table has, ids, order, labels and options included.
            # A new version, an audit row and a bumped `schema_version` would make every other
            # client's `expected_version` stale for a change that changed nothing.
            return self._read(table, previous, can_edit=True)
        await self._check_references(ctx, columns, previous)
        change = diff(previous, columns)
        await self._refuse_dependents(ctx, table, column_ids=change.archived | change.retyped)
        numbered = _newly_numbered(previous, columns)
        if change.retyped or numbered:
            # Rewritten values and their history count toward the organization's storage,
            # taken in the order a record write takes it; over the limit, nothing is written.
            await lock_storage(self.db, ctx)
            async with self.db.begin_nested():
                rewritten: list[UUID] = []
                if change.retyped:
                    columns, rewritten = await self._retype(
                        ctx,
                        table,
                        previous,
                        columns,
                        change.retyped,
                        clear=frozenset(data.clear_unconvertible),
                        expected=data.expected_losses,
                        zone=ZoneInfo(data.time_zone),
                    )
                for column_id in numbered:
                    rewritten += await self._number_records(ctx, table, column_id)
                await self._enforce_record_sizes(ctx, table, rewritten)
                await enforce_storage(self.db, ctx, table)
        await self._refuse_empty_required(table, columns, change.required)
        await stop_changed(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            column_ids=_refilled(previous, built),
        )
        version = table.schema_version + 1
        await virtual_table_repo.add_schema_version(
            self.db,
            table_id=table.id,
            version=version,
            columns=_dump(columns),
            created_by=ctx.subject_id,
        )
        table = await virtual_table_repo.update_table(
            self.db, table=table, update_data={"schema_version": version}
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="table.schema_changed",
            target_type="table",
            target_id=str(table.id),
            details={"version": version, "archived_columns": len(change.archived)},
        )
        return self._read(table, columns, can_edit=True)

    async def _plan_retypes(
        self,
        table: VirtualTable,
        previous: list[ColumnDef],
        columns: list[ColumnDef],
        retyped: frozenset[UUID],
        zone: tzinfo,
    ) -> list[_Retype]:
        """What each type change does to every value its column holds, before anything is written.

        Text that becomes a choice gains an option for each distinct value it holds.

        Raises:
            InvalidSchemaError: Text holds more distinct values than a choice column can have.
        """
        before = {column.id: column for column in previous}
        return [
            await self._plan_retype(table, index, before[column.id], column, zone)
            for index, column in enumerate(columns)
            if column.id in retyped
        ]

    async def _plan_retype(
        self, table: VirtualTable, index: int, old: ColumnDef, column: ColumnDef, zone: tzinfo
    ) -> _Retype:
        """One column's type change, value by value: see :meth:`_plan_retypes`."""
        held = await virtual_table_repo.column_values(
            self.db, table_id=table.id, column_id=column.id
        )
        if column.type == "single_select" and old.type in ("text", "long_text"):
            column = _with_choices(index, column, [value for _record, value in held])
        plan = _Retype(index=index, old=old, column=column)
        for record_id, value in held:
            outcome = classify(value, old, column, zone=zone)
            if outcome.fate == "unchanged":
                plan.unchanged += 1
            elif outcome.fate == "rewritten":
                plan.changed.append((record_id, value, outcome.value))
            else:
                plan.refused.append((record_id, value))
        return plan

    async def _retype(
        self,
        ctx: AuthContext,
        table: VirtualTable,
        previous: list[ColumnDef],
        columns: list[ColumnDef],
        retyped: frozenset[UUID],
        *,
        clear: frozenset[UUID],
        expected: Mapping[UUID, str],
        zone: tzinfo,
    ) -> tuple[list[ColumnDef], list[UUID]]:
        """Rewrite every record's value of each column whose type changed, or refuse;
        the columns as changed, and the records rewritten.

        All of a change's values are converted before any is written, so a change
        some value does not survive writes nothing - unless its column is in `clear`
        and `expected` holds the digest of exactly those values from the preview the
        person confirmed, when those cells are emptied, their old values kept in
        history. A value the conversion leaves as it was is not written, so its
        record keeps its revision.

        Raises:
            InvalidSchemaError: A value does not read as its column's new type and the
                column is not to be cleared, or is required; or text holds more distinct
                values than a choice column can have.
            LossesChangedError: The values a cleared column would empty are not the
                ones its preview showed: written since, or no preview named.
        """
        plans = await self._plan_retypes(table, previous, columns, retyped, zone)
        result = list(columns)
        for plan in plans:
            result[plan.index] = plan.column
            if not plan.refused:
                continue
            if plan.column.id not in clear:
                raise InvalidSchemaError(
                    f"columns.{plan.index}.type",
                    f"{len(plan.refused)} records hold a value that does not read as "
                    f"{plan.column.type}, such as {str(plan.refused[0][1])[:40]!r}. Change them "
                    "first, confirm emptying them, or add a new column.",
                )
            if not plan.column.nullable:
                raise InvalidSchemaError(
                    f"columns.{plan.index}.type",
                    f"{len(plan.refused)} records hold a value that does not read as "
                    f"{plan.column.type}, and a required column cannot be emptied. Make it "
                    "optional first.",
                )
        # The consent to empty is to empty what the preview showed: a value written
        # since, or one swapped for another at the same count, is refused unseen
        # otherwise (#3959 review). Checked under the table's lock, in this transaction.
        stale = [
            str(plan.column.id)
            for plan in plans
            if plan.refused
            and plan.column.id in clear
            and expected.get(plan.column.id) != _losses(plan, zone)
        ]
        if stale:
            raise LossesChangedError(stale)
        source = (await source_for(self.db, ctx)).stored()
        rewritten: list[UUID] = []
        for plan in plans:
            written = [
                *plan.changed,
                *(
                    (record_id, value, None)
                    for record_id, value in (plan.refused if plan.column.id in clear else [])
                ),
            ]
            revisions = await virtual_table_repo.rewrite_column(
                self.db,
                table_id=table.id,
                column_id=plan.column.id,
                values=[(record_id, new) for record_id, _old, new in written],
                updated_by=ctx.subject_id,
                source=source,
            )
            key = str(plan.column.id)
            await virtual_table_repo.add_history_rows(
                self.db,
                organization_id=table.organization_id,
                table_id=table.id,
                operation="retype",
                actor_user_id=ctx.subject_id,
                source=source,
                rows=[
                    (
                        record_id,
                        revisions[record_id],
                        {key: old},
                        {} if new is None else {key: new},
                    )
                    for record_id, old, new in written
                ],
            )
            rewritten.extend(record_id for record_id, _old, _new in written)
        return result, rewritten

    async def _enforce_record_sizes(
        self, ctx: AuthContext, table: VirtualTable, record_ids: list[UUID]
    ) -> None:
        """Refuse a schema change that leaves a record it rewrote over the record limit.

        A number added, or a value converted to a longer form, grows each record it
        touches; one past the limit would refuse its next edit, of any field. The
        organization's storage check does not see one record (#3959 review).

        Raises:
            QuotaExceededError: A rewritten record is over the limit, named by id.
        """
        limit = settings.TABLES_MAX_RECORD_BYTES
        over = [
            record_id
            for record_id, values in await virtual_table_repo.oversized(
                self.db, table_id=table.id, record_ids=record_ids, limit=limit
            )
            if record_size(values) > limit
        ]
        if over:
            await refuse(
                ctx,
                quota="record_bytes",
                limit=limit,
                message=(
                    f"The change would leave {len(over)} records larger than {limit} bytes, "
                    f"such as record {over[0]}. Shorten their values first."
                ),
                target_id=table.id,
            )

    async def preview_schema(
        self, ctx: AuthContext, table_id: UUID, data: SchemaUpdate
    ) -> SchemaPreview:
        """What `update_schema` with `data` would do to the values of each column changing type.

        Read without writing anything, under the same checks the change itself runs
        first, so a change refused for its columns or its dependents is refused here.

        Raises:
            SchemaVersionConflictError: `expected_version` is not the current one.
            InvalidSchemaError: The columns are inconsistent.
            SchemaDependencyError: Something depends on a column this archives or retypes.
            AuthorizationError: A task board this caller may work on but not reshape.
        """
        table = await self._load_table(ctx, table_id, Perm.TABLES_EDIT)
        self._ensure_live(table)
        await self._ensure_manages_board(ctx, table)
        if data.expected_version != table.schema_version:
            raise SchemaVersionConflictError(
                expected_version=data.expected_version, current_version=table.schema_version
            )
        previous = await self._columns(table)
        columns = build_columns(data.columns, previous)
        await self._check_references(ctx, columns, previous)
        change = diff(previous, columns)
        await self._refuse_dependents(ctx, table, column_ids=change.archived | change.retyped)
        zone = ZoneInfo(data.time_zone)
        # Each column is planned, summed up and let go before the next: a preview
        # keeps counts and a few examples, never every cell of every column at once
        # (Codex on #3959).
        before = {column.id: column for column in previous}
        return SchemaPreview(
            columns=[
                _preview(
                    await self._plan_retype(table, index, before[column.id], column, zone), zone
                )
                for index, column in enumerate(columns)
                if column.id in change.retyped
            ]
        )

    async def _number_records(
        self, ctx: AuthContext, table: VirtualTable, column_id: UUID
    ) -> list[UUID]:
        """Give each record without a number in this column the next one, oldest first;
        the records numbered.

        Each numbered record takes a new revision and a history entry, as a type
        change's rewrite does, and no trigger hears of it.
        """
        waiting = await virtual_table_repo.records_without(
            self.db, table_id=table.id, column_id=column_id
        )
        if not waiting:
            return []
        first = await virtual_table_repo.take_numbers(
            self.db, table_id=table.id, column_id=column_id, count=len(waiting)
        )
        numbers = [(record_id, first + index) for index, record_id in enumerate(waiting)]
        source = (await source_for(self.db, ctx)).stored()
        revisions = await virtual_table_repo.rewrite_column(
            self.db,
            table_id=table.id,
            column_id=column_id,
            values=numbers,
            updated_by=ctx.subject_id,
            source=source,
        )
        key = str(column_id)
        await virtual_table_repo.add_history_rows(
            self.db,
            organization_id=table.organization_id,
            table_id=table.id,
            operation="update",
            actor_user_id=ctx.subject_id,
            source=source,
            rows=[
                (record_id, revisions[record_id], {}, {key: number})
                for record_id, number in numbers
            ],
        )
        return waiting

    async def _stamp_fills(self, ctx: AuthContext, columns: list[ColumnDef]) -> list[ColumnDef]:
        """Name the caller as the member each new or changed fill runs as.

        A fill runs with the access of whoever set it, so setting one is refused to a
        caller who may not run its agent: otherwise a member could hand an agent they
        cannot use to a table and have it run in their name.

        Raises:
            InvalidSchemaError: The caller is no member, or may not run the agent.
        """
        from app.services.agent_registry import AgentRegistryService

        stamped: list[ColumnDef] = []
        for index, column in enumerate(columns):
            fill = column.fill
            if fill is None or fill.configured_by is not None or column.archived:
                stamped.append(column)
                continue
            if ctx.user_id is None:
                raise InvalidSchemaError(
                    f"columns.{index}.fill",
                    "Only a member can set an agent to fill a column, because it runs as them",
                )
            try:
                await AgentRegistryService(self.db).get_runnable_spec(ctx, fill.agent_id)
            except NotFoundError, AuthorizationError, BadRequestError:
                raise InvalidSchemaError(
                    f"columns.{index}.fill.agent_id",
                    "Choose a published agent you may run",
                ) from None
            stamped.append(
                column.model_copy(
                    update={"fill": fill.model_copy(update={"configured_by": ctx.user_id})}
                )
            )
        return stamped

    async def _check_references(
        self, ctx: AuthContext, columns: list[ColumnDef], previous: list[ColumnDef]
    ) -> None:
        """Each new or changed link names a live table the caller can see, and each
        lookup and rollup a column of it that its reading suits.

        A column the change leaves as it was is not asked again: a linked table
        archived since, or a column it read archived since, leaves the column
        reading nothing rather than blocking every later edit of this table.
        """
        defaults = {
            str(column.id): column.default
            for column in columns
            if column.default is not None
            and (
                not previous
                or next((old.default for old in previous if old.id == column.id), None)
                != column.default
            )
        }
        problems = await principal_problems(self.db, ctx, columns, defaults)
        if problems:
            key, message = problems[0]
            index = next(index for index, column in enumerate(columns) if str(column.id) == key)
            raise InvalidSchemaError(f"columns.{index}.default", message)
        unchanged = {column.id: column for column in previous}
        # The table each link column reads, which `build_columns` checked every
        # lookup and rollup names.
        linked = {
            column.id: column.link_table_id
            for column in columns
            if column.type == "link" and column.link_table_id is not None
        }
        for index, column in enumerate(columns):
            if column.archived or unchanged.get(column.id) == column:
                continue
            if column.type == "link" and column.link_table_id is not None:
                await self._linked_table(ctx, column.link_table_id, f"columns.{index}")
            elif column.type in READ_THROUGH_LINK and column.link_column_id is not None:
                where = f"columns.{index}"
                target = await self._linked_table(ctx, linked[column.link_column_id], where)
                _check_reading(index, column, await self._columns(target))

    async def _linked_table(self, ctx: AuthContext, table_id: UUID, where: str) -> VirtualTable:
        try:
            table = await self._load_table(ctx, table_id, Perm.TABLES_VIEW)
        except NotFoundError:
            raise InvalidSchemaError(
                f"{where}.link_table_id", "That table does not exist or you cannot see it"
            ) from None
        if table.archived_at is not None:
            raise InvalidSchemaError(f"{where}.link_table_id", "That table is archived")
        return table

    async def _claim_name(self, ctx: AuthContext, name: str) -> None:
        """Refuse a name a live table holds, serialized so two creates cannot both pass."""
        await hold_subject(self.db, LockScope.VIRTUAL_TABLE_NAMES_PER_ORG, ctx.organization_id)
        if await virtual_table_repo.get_live_table_by_name(
            self.db, name, organization_id=ctx.organization_id
        ):
            raise AlreadyExistsError(
                message=f"A table named '{name}' already exists. Choose a different name.",
                details={"name": name},
            )

    async def _refuse_empty_required(
        self, table: VirtualTable, columns: list[ColumnDef], required: frozenset[UUID]
    ) -> None:
        for index, column in enumerate(columns):
            if column.id in required and await virtual_table_repo.count_records_without_value(
                self.db, table_id=table.id, column_id=column.id
            ):
                raise InvalidSchemaError(
                    f"columns.{index}.nullable",
                    "Some records have no value for this column, so it cannot become required. "
                    "Fill them in first.",
                )

    async def _refuse_dependents(
        self, ctx: AuthContext, table: VirtualTable, *, column_ids: frozenset[UUID] | None
    ) -> None:
        if column_ids is not None and not column_ids:
            return
        dependents = await find_dependents(
            self.db,
            organization_id=ctx.organization_id,
            table_id=table.id,
            column_ids=column_ids,
            caller=ctx,
        )
        if dependents:
            raise SchemaDependencyError(
                [
                    {"kind": dependent.kind, "id": dependent.id, "name": dependent.name}
                    for dependent in dependents
                ]
            )


def _refilled(previous: list[ColumnDef], built: list[ColumnDef]) -> list[UUID]:
    """Columns that had a fill and now have another, none, a new type, or are archived.

    `build_columns` keeps an unchanged fill as it was, stamped, and leaves a changed
    one unstamped, so an unstamped fill on a column that had one is a changed fill. A
    new type changes what an answer asked for under the old one is written as - a
    choice's option id would land as text (Codex on #3959) - with the fill unchanged.
    """
    now = {column.id: column for column in built}
    changed = []
    for old in previous:
        if old.fill is None:
            continue
        new = now.get(old.id)
        if (
            new is None
            or new.archived
            or new.type != old.type
            or new.fill is None
            or new.fill.configured_by is None
        ):
            changed.append(old.id)
    return changed


def _newly_numbered(previous: Sequence[ColumnDef], columns: Sequence[ColumnDef]) -> list[UUID]:
    """The live automatic number columns a schema change adds or brings back from the archive.

    Records written while such a column was not live hold no number for it, so the
    change numbers them; a column that stays live has numbered every record already.
    """
    before = {column.id: column for column in previous}
    return [
        column.id
        for column in columns
        if column.type == "autonumber"
        and not column.archived
        and (column.id not in before or before[column.id].archived)
    ]


_SUMMED: frozenset[ColumnTypeName] = frozenset({"number", "integer", "rating"})
_ORDERED: frozenset[ColumnTypeName] = frozenset({"number", "integer", "rating", "date", "datetime"})


def _check_reading(index: int, column: ColumnDef, target_columns: list[ColumnDef]) -> None:
    """The linked table's column a lookup or rollup reads exists, and suits what it does."""
    if column.target_column_id is None:  # a rollup that counts the links reads no column
        return
    where = f"columns.{index}.target_column_id"
    target = next((c for c in target_columns if c.id == column.target_column_id), None)
    if target is None or target.archived:
        raise InvalidSchemaError(where, "That is not a live column of the linked table")
    if target.type in COMPUTED_TYPES or target.type == "link":
        raise InvalidSchemaError(
            where, "A lookup reads a column holding values, not another link or worked-out one"
        )
    if column.aggregate in ("sum", "avg") and target.type not in _SUMMED:
        raise InvalidSchemaError(where, f"A {column.aggregate} reads a column of numbers")
    if column.aggregate in ("min", "max") and target.type not in _ORDERED:
        raise InvalidSchemaError(where, f"A {column.aggregate} reads a column of numbers or dates")


_EXAMPLES = 3
_EXAMPLE_LENGTH = 80


@dataclass
class _Retype:
    """One column's type change, worked out value by value before anything is written."""

    index: int
    old: ColumnDef
    column: ColumnDef
    unchanged: int = 0
    #: Each rewritten record, with the value it held and the one it takes.
    changed: list[tuple[UUID, CellValue, CellValue]] = field(default_factory=list)
    #: Each record whose value does not read as the new type, with that value.
    refused: list[tuple[UUID, CellValue]] = field(default_factory=list)


def _shown(value: CellValue, column: ColumnDef) -> str:
    if value is None:
        return ""
    try:
        text = as_text(value, column)
    except CellProblem:
        text = str(value)
    return text[:_EXAMPLE_LENGTH]


def _losses(plan: _Retype, zone: tzinfo) -> str:
    """The digest of what a type change would empty: the new type, the zone it reads
    dates in, and each record with the value it would lose."""
    held = sorted((str(record_id), value) for record_id, value in plan.refused)
    encoded = json.dumps(
        [plan.column.type, str(zone), held], sort_keys=True, default=str, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode()).hexdigest()[:32]


def _preview(plan: _Retype, zone: tzinfo) -> TypeChangePreview:
    rewritten = [
        ConversionExample(before=_shown(old, plan.old), after=_shown(new, plan.column))
        for _record, old, new in plan.changed[:_EXAMPLES]
    ]
    unconvertible = [
        ConversionExample(before=_shown(value, plan.old), after=None)
        for _record, value in plan.refused[:_EXAMPLES]
    ]
    return TypeChangePreview(
        column_id=plan.column.id,
        label=plan.column.label,
        from_type=plan.old.type,
        to_type=plan.column.type,
        unchanged=plan.unchanged,
        rewritten=len(plan.changed),
        unconvertible=len(plan.refused),
        can_clear=plan.column.nullable,
        losses=_losses(plan, zone),
        examples=[*rewritten, *unconvertible],
    )


def _with_choices(index: int, column: ColumnDef, values: list[CellValue]) -> ColumnDef:
    """A text column becoming a choice, with an option for each distinct value it holds."""
    live = {option.label for option in column.options if not option.archived}
    missing = [label for label in option_labels(values) if label not in live]
    if len(column.options) + len(missing) > MAX_OPTIONS:
        raise InvalidSchemaError(
            f"columns.{index}.type",
            f"It holds {len(live) + len(missing)} different values, more than the "
            f"{MAX_OPTIONS} choices a column can have.",
        )
    if any(len(label) > MAX_LABEL for label in missing):
        raise InvalidSchemaError(
            f"columns.{index}.type",
            f"Some values are longer than {MAX_LABEL} characters, the most a choice can be.",
        )
    added = [OptionDef(id=uuid4(), label=label, archived=False) for label in missing]
    return column.model_copy(update={"options": [*column.options, *added]})
