"""A CSV file imported into a table in the background, part by part."""

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ImportState(enum.StrEnum):
    # The browser is still sending the file's parts.
    UPLOADING = "uploading"
    # Every part arrived; the worker reads it a batch of rows at a time.
    RUNNING = "running"
    DONE = "done"
    STOPPED = "stopped"


class ImportStop(enum.StrEnum):
    """Why an import ended before the file did."""

    # A person pressed Stop.
    ASKED = "asked"
    # The table holds as many records as it may, or the organization's table storage is full.
    LIMIT = "limit"
    # The member it runs as can no longer edit the table, or the table was archived.
    ACCESS = "access"
    # The file is not UTF-8 text, or one of its rows is longer than a row may be.
    UNREADABLE = "unreadable"
    # The upload was left unfinished for longer than an upload is kept.
    EXPIRED = "expired"
    # The worker stopped making progress on it.
    FAILED = "failed"
    # A column the file goes to was archived, removed or retyped since the import began.
    CHANGED = "changed"


class TableImport(Base):
    """One file being imported into one table, and how far the worker got.

    The file is stored as fixed-size parts, every one `part_bytes` long but the
    last, so a byte offset names its part without reading any. `offset` is the
    byte the next row starts at and moves only in the transaction that writes the
    rows before it, so a worker that dies re-reads no row it already wrote.

    `mapping` is the table column each of the file's columns goes to, in the file's
    order: a column id, `"external_id"`, or null for one not imported. `failures`
    keeps the first refused rows, each `{"line", "message"}`; `refused` counts all.
    `api_key_id` is the key the import was started with, whose scopes bound the rows
    it writes; an import started in the console has none.
    """

    __tablename__ = "table_imports"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    table_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    received_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    part_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    delimiter: Mapped[str] = mapped_column(String(1), nullable=False)
    mapping: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    # Each mapped column's type when the import began, by column id: a column archived
    # or retyped since stops the import rather than dropping its values unseen.
    targets: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    update_existing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The IANA zone the file's timestamps without an offset are read in: the importer's.
    time_zone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    stop_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    offset: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    rows_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    refused: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failures: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    # Whether the file's parts are still in storage; cleared once they are removed.
    stored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.clock_timestamp(),
        nullable=False,
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            ondelete="CASCADE",
            name="table_imports_org_table_fkey",
        ),
        Index("table_imports_table_idx", "table_id", "created_at"),
        Index("table_imports_sweep_idx", "state", "updated_at"),
        Index(
            "uq_table_imports_unfinished",
            "table_id",
            unique=True,
            postgresql_where=text("state IN ('uploading', 'running')"),
        ),
        CheckConstraint("state IN ('uploading', 'running', 'done', 'stopped')", name="state"),
        CheckConstraint(
            "stop_reason IS NULL OR stop_reason IN "
            "('asked', 'limit', 'access', 'unreadable', 'expired', 'failed', 'changed')",
            name="stop_reason",
        ),
        CheckConstraint("delimiter IN (',', ';', '\t')", name="delimiter"),
        CheckConstraint(
            "size_bytes > 0 AND part_bytes > 0 AND received_bytes BETWEEN 0 AND size_bytes "
            'AND "offset" BETWEEN 0 AND size_bytes',
            name="bytes",
        ),
        CheckConstraint(
            "rows_read >= 0 AND created >= 0 AND updated >= 0 AND refused >= 0", name="counts"
        ),
        CheckConstraint(
            "jsonb_typeof(mapping) = 'array' AND jsonb_typeof(failures) = 'array'",
            name="arrays",
        ),
    )

    def __repr__(self) -> str:
        return f"<TableImport(table={self.table_id}, state={self.state})>"
