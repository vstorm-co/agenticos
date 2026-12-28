"""SyncSource model - stores RAG sync source configurations."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.db.routine_pause import track_source_paused_at


class SyncSource(TimestampMixin, Base):
    """Configurable connector source for RAG document synchronization.

    Belongs to an organization - and now says so in the column as well as here.
    It was nullable, and the CLI created rows without one, which is what kept
    this table's credentials out of the vault: an envelope is derived from its
    owner's id, so a row with no owner has nothing to bind a ciphertext to
    (#937). `collection_name` stays nullable - a source without a collection is
    an org-level "integration template" not yet assigned to a knowledge base.

    **The credential is a vault secret referenced by id, not a value in
    `config`.** `config` holds what a connector needs to *find* the documents -
    a folder id, a bucket, a prefix - and nothing that has to be kept. The
    service account JSON and the AWS key pair used to sit in this JSONB column
    encrypted by `app/core/crypto.py`, one deployment-wide Fernet key for every
    tenant, which is the weakness the vault exists to remove; and being per
    source rather than per organization, one Drive credential feeding five
    collections was the same secret pasted five times and rotated in five
    places.
    """

    __tablename__ = "sync_sources"
    # A schedule is a positive number of minutes; manual is `NULL`. The dispatcher treats
    # any other value as a schedule, so `0` would sync on every tick.
    __table_args__ = (
        CheckConstraint(
            "schedule_minutes IS NULL OR schedule_minutes > 0", name="schedule_minutes_positive"
        ),
    )
    # `paused_at` is written by a row trigger, so an update has to read it back.
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    connector_type: Mapped[str] = mapped_column(String(20), nullable=False)
    collection_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # The knowledge base this source syncs into, recorded when the source is
    # pointed at one. `collection_name` is not unique, so re-resolving the base
    # from the name filed one base's syncs under another of the same name and
    # let a source outlive its base (#2551). `SET NULL` is a backstop only:
    # deleting a base detaches and deactivates its sources first
    # (`CollectionAccessService.detach_sources_targeting`), and a sync refuses a
    # source with no base rather than writing anywhere.
    knowledge_base_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("knowledge_bases.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    config: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False, server_default="{}")
    # Nullable, and `SET NULL` rather than `RESTRICT`, for the same reason
    # `KnowledgeBase.embedding_secret_id` is: deleting a credential from the
    # vault must not be blocked by a row somewhere that points at it. What
    # follows is a sync that refuses with "this source has no credential"
    # instead of one that runs on a stale copy - the connectors have no
    # deployment-wide fallback and must not grow one.
    secret_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organization_secrets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Which part of the organization the documents this source brings in belong
    # to, stamped on every chunk it ingests. Free text, and per source rather
    # than per document, because that is how a deployment actually carries it: a
    # shared folder is a department's, and nobody labels a thousand files one at
    # a time. `None` leaves the dimension absent, which is what every chunk
    # carried before this existed - and an absent value fails a filter closed, by
    # design (#1777).
    organizational_unit: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sync_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="new_only")
    schedule_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # When the source was last switched off, kept by a row trigger like a routine's
    # (`app.db.routine_pause`); null while it is on. Never written by the application.
    paused_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        server_default=FetchedValue(),
        server_onupdate=FetchedValue(),
    )
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Since when the connector has reported the source's credential refused;
    # `None` while it works. A sync that authenticated clears it.
    credential_refused_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # What the source's content was at when its last clean run finished, as
    # `SyncState` - a repository branch's head commit and a fingerprint of the
    # configuration it was read under. Written only by a run that finished with
    # nothing failed, so a partial one is retried in full next time rather than
    # skipped as current (#987). `None` for a connector that cannot answer
    # `remote_version`, and for a source that has not finished a run yet.
    sync_state: Mapped[dict[str, str] | None] = mapped_column(JSONB, nullable=True)
    # Who bound this source to its organization connected account (F-971). The
    # worker rebuilds their context for every grant. Losing the creator through
    # SET NULL must never turn a checked source into a pre-migration binding.
    legacy_account_binding: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


track_source_paused_at(SyncSource.__table__, SyncSource.__tablename__)
