"""Virtual Tables - typed records an organization keeps for its agents and workflows.

A virtual table is *metadata plus JSONB*, not a physical SQL table. The
alternative - one `CREATE TABLE` per user-defined table - would put DDL on the
request path, hand tenants a way to grow the catalog without bound, and make a
column rename a migration. Here the shape of a table lives in
`virtual_table_schema_versions` and its rows live in `virtual_table_records`, so
the physical schema never changes and every query is scoped by
`organization_id` and `table_id`.

Four rules shape the rest of this module:

- **Stable identifiers.** A table, a column and a select option each have an id
  that survives a rename. Record values are keyed by *column id*, so renaming a
  column rewrites one schema version and no records.
- **Schema versions are immutable snapshots.** A schema change appends version N+1
  and never edits N. A record remembers the version it was last written under, so
  what a record meant when it was written stays answerable. A column is
  archived, never deleted: its values stay readable, and writing to it is refused.
- **A record has a revision.** Every change increments it, and an update or a
  delete must name the revision it saw, so two people editing one record cannot
  silently overwrite each other.
- **The history outlives the row.** `virtual_table_record_history` keeps no
  foreign key to a record, because a hard delete must not delete the trail of it.

The idempotency receipts and the created-event outbox are written in the same
transaction as the change they describe - see `app/services/virtual_tables/`.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.resource_icons import ResourceIconName
from app.db.base import Base, TimestampMixin
from app.db.models.resource_grant import Visibility


class VirtualTable(Base, TimestampMixin):
    """One table: a name, an owner, a visibility, and a pointer to its schema version."""

    __tablename__ = "virtual_tables"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, default=Visibility.PRIVATE.value
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    icon: Mapped[ResourceIconName | None] = mapped_column(String(32), nullable=True)
    default_view_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "table_views.id",
            ondelete="SET NULL",
            use_alter=True,
            name="virtual_tables_default_view_id_fkey",
        ),
        nullable=True,
        index=True,
    )
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Archiving keeps the rows and the history readable and refuses writes. A
    # ordinary table stays because a workflow or view may still name it. Managed
    # task tables are purged when their owning scope is deleted.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # Not a second key: it is what the composite foreign keys of the records,
        # history and outbox point at, so a child row cannot name a table from
        # another organization than its own `organization_id`.
        UniqueConstraint("organization_id", "id", name="uq_virtual_table_org_id"),
        # Unique among live tables only, so an archived table's name can be reused.
        Index(
            "uq_virtual_table_org_name",
            "organization_id",
            "name",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        CheckConstraint("visibility IN ('private', 'team', 'org')", name="visibility"),
        CheckConstraint("schema_version >= 1", name="schema_version"),
    )

    def __repr__(self) -> str:
        return f"<VirtualTable(org={self.organization_id}, name={self.name})>"


class VirtualTableSchemaVersion(Base):
    """One immutable snapshot of a table's columns."""

    __tablename__ = "virtual_table_schema_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    table_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("virtual_tables.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # A list of column definitions, ordered as the table shows them. Validated by
    # `app.schemas.virtual_table.ColumnDef` on the way in and out; the column
    # type registry decides what a value of each type may be.
    columns: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # When the version was written - after its transaction took the table's lock - not
    # when that transaction began: a conversion that waited on an edit must read as
    # later than the edit when an old revision is restored (#3959 review).
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("table_id", "version", name="uq_virtual_table_schema_version"),
        CheckConstraint("version >= 1", name="version"),
    )

    def __repr__(self) -> str:
        return f"<VirtualTableSchemaVersion(table={self.table_id}, version={self.version})>"


class VirtualTableCounter(Base):
    """The last number an automatic number column of a table gave out.

    One row per column, made by its first number. Taken with an upsert that
    returns the new value, so two inserts never share a number, and never
    lowered: a deleted record's number is not given again.
    """

    __tablename__ = "virtual_table_counters"

    table_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("virtual_tables.id", ondelete="CASCADE"),
        primary_key=True,
    )
    column_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    last_value: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (CheckConstraint("last_value >= 1", name="last_value"),)


class VirtualTableRecord(Base, TimestampMixin):
    """One record: values keyed by column id, a revision, and an optional external id."""

    __tablename__ = "virtual_table_records"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    table_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    # The caller's own key for the record - an order number, a file name. Unique
    # per table when set, which is what lets an upsert find "the same record".
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    values: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # When the write ran, not when its transaction began, as `created_at` is written: a
    # batch import compares it with the time it began, and an edit that waited on a lock
    # until after that moment must read as later.
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.clock_timestamp(), nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    created_source: Mapped[dict[str, str | int | bool | None] | None] = mapped_column(
        JSONB, nullable=True
    )
    updated_source: Mapped[dict[str, str | int | bool | None] | None] = mapped_column(
        JSONB, nullable=True
    )
    # Where each agent-filled cell came from, by column id: the fill, the run, its
    # sources and whether it needs a person's look (#3900). Apart from `values`, so
    # filters, sorts and formulas never see it; a person's edit of a cell drops its entry.
    cell_meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            ondelete="CASCADE",
            name="virtual_table_records_org_table_fkey",
        ),
        Index(
            "uq_virtual_table_record_external_id",
            "table_id",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
        # The default order of a listing, so a page is an index range scan.
        Index("virtual_table_records_table_created_idx", "table_id", "created_at", "id"),
        # A table's latest change, which the Tables home lists and orders tables by.
        Index(
            "virtual_table_records_table_changed_idx",
            "table_id",
            text("COALESCE(updated_at, created_at) DESC"),
        ),
        CheckConstraint("revision >= 1", name="revision"),
        CheckConstraint("schema_version >= 1", name="schema_version"),
    )

    def __repr__(self) -> str:
        return f"<VirtualTableRecord(table={self.table_id}, id={self.id}, rev={self.revision})>"


class VirtualTableRecordHistory(Base):
    """One change to a record, and who made it.

    What `before` and `after` hold depends on `operation`, which is what keeps a row's
    size bounded by the record limit rather than by how often the record is edited:

    - `create`: `before` is empty and `after` is the whole record.
    - `update`: only the cells that changed. `before` holds their earlier values and
      `after` their new ones, and a column absent from one side was empty there.
    - `delete`: `before` is the whole record and `after` is empty. A record over the size limit
      (one that predates it, or was written before it was lowered) keeps no values: `before`
      is `{"omitted": {"bytes": <its size>, "limit": <the limit>}}`.

    `record_id` is deliberately not a foreign key: a hard delete removes the row
    and must leave this behind, until the retention window removes it.
    """

    __tablename__ = "virtual_table_record_history"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    table_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    source: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="Who or what made the change, as `RecordSource.stored()`; empty on rows "
        "written before 0433_record_history_source, which name only their member",
    )
    # When the row was written, as a schema version is stamped, so an edit and a
    # conversion that waited on it keep their real order (#3959 review).
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            ondelete="CASCADE",
            name="virtual_table_record_history_org_table_fkey",
        ),
        Index("virtual_table_record_history_record_idx", "record_id", "revision"),
        # What the retention sweep scans: one organization's rows older than a cutoff.
        Index("virtual_table_record_history_org_created_idx", "organization_id", "created_at"),
        CheckConstraint(
            # `retype`: a column's type change rewrote the cell, so its `before` is
            # in the old type and a restore must not replay it.
            "operation IN ('create', 'update', 'delete', 'retype')",
            name="operation",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<VirtualTableRecordHistory(record={self.record_id}, rev={self.revision}, "
            f"op={self.operation})>"
        )


class VirtualTableReceipt(Base):
    """The stored outcome of a keyed write, so a retry returns it instead of writing again.

    Scoped to the organization, the principal and the operation: two callers
    that pick the same key, or one caller using it for two operations, never
    meet. `payload_hash` is what makes a reused key with a changed body a
    refusal rather than a silent replay of the old answer.

    `table_id` is set on a `record.batch` receipt only: its outcome holds the
    refused rows' details, which can carry personal data, and does not name the
    table, so a table purge finds it by this column. Legacy receipts whose result
    was erased retain their key without a table until the normal expiry.
    """

    __tablename__ = "virtual_table_receipts"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    principal_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    operation_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    table_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "principal_id",
            "operation",
            "operation_key",
            name="uq_virtual_table_receipt_key",
        ),
        CheckConstraint(
            "operation <> 'record.batch' OR table_id IS NOT NULL OR outcome = '{\"_purged\": true}'::jsonb",
            name="batch_names_table",
        ),
        Index("virtual_table_receipts_org_created_idx", "organization_id", "created_at"),
        CheckConstraint(
            "operation IN ('record.create', 'record.update', 'record.delete', 'record.upsert', "
            "'record.batch', 'table.create')",
            name="operation",
        ),
    )

    def __repr__(self) -> str:
        return f"<VirtualTableReceipt(op={self.operation}, key={self.operation_key})>"


class VirtualTableOutbox(Base):
    """An event written with the change that caused it, for a worker to deliver.

    Only `table.record.created` exists so far. A row here means the record
    committed; a consumer claims undelivered rows in its own session and marks
    `dispatched_at` when it has handed them on.
    """

    __tablename__ = "virtual_table_outbox"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    table_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            ondelete="CASCADE",
            name="virtual_table_outbox_org_table_fkey",
        ),
        Index(
            "virtual_table_outbox_pending_idx",
            "created_at",
            postgresql_where=text("dispatched_at IS NULL"),
        ),
        # The retention sweep reaches undispatched rows per organization (a
        # dead-letter cutoff, #1785), and a worker outage leaves every tenant's
        # rows undispatched - so without the organization in the key each
        # tenant's sweep scans every other tenant's pending rows through the index above.
        Index(
            "virtual_table_outbox_org_pending_idx",
            "organization_id",
            "created_at",
            postgresql_where=text("dispatched_at IS NULL"),
        ),
        # The other half of the outbox: delivered rows, which the retention sweep removes.
        Index(
            "virtual_table_outbox_dispatched_idx",
            "organization_id",
            "dispatched_at",
            postgresql_where=text("dispatched_at IS NOT NULL"),
        ),
        CheckConstraint(
            "event_type IN ('table.record.created', 'table.record.updated', "
            "'table.record.deleted')",
            name="event_type",
        ),
    )

    def __repr__(self) -> str:
        return f"<VirtualTableOutbox(event={self.event_type}, record={self.record_id})>"


class VirtualTableMedia(Base, TimestampMixin):
    """Bounded images retained with the table, protected by its grants."""

    __tablename__ = "virtual_table_media"
    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False, index=True
    )
    table_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    mime_type: Mapped[str] = mapped_column(String(32), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            ondelete="CASCADE",
            name="virtual_table_media_org_table_fkey",
        ),
        CheckConstraint("octet_length(data) BETWEEN 1 AND 5242880", name="media_size"),
        CheckConstraint(
            "mime_type IN ('image/png', 'image/jpeg', 'image/gif', 'image/webp')", name="media_type"
        ),
    )

    def __repr__(self) -> str:
        return f"<VirtualTableMedia(id={self.id}, table={self.table_id})>"
