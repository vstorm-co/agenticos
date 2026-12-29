"""RAGDocument model - tracks documents ingested into RAG collections."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ingestion_progress import IngestionProgressSnapshot
from app.db.base import Base, TimestampMixin
from app.db.vector_tables import VectorWriterKind


class DocumentStatus(enum.StrEnum):
    """Where a tracked document is in its ingestion.

    Imported originals and parsed snapshots start `STORED`, without vectors.
    An upload or explicit reindex moves to `PROCESSING`, then `DONE` or `ERROR`.
    It is an enum because it was not one - the listing's `indexed` count
    filtered on a fourth value, `"completed"`, that nothing has ever written, so
    every knowledge base in the product reported `indexed_count: 0` however many
    documents had finished (#148).
    """

    STORED = "stored"
    PROCESSING = "processing"
    DONE = "done"
    ERROR = "error"


class ParseState(enum.StrEnum):
    """Where a stored original's preview parse is: parsed without being indexed.

    Null on a row nobody asked to preview. A preview writes the parsed-text
    snapshot (`parsed_content_path`) and leaves the row `STORED`; indexing it is
    a separate, explicit step.
    """

    PARSING = "parsing"
    PARSED = "parsed"
    FAILED = "failed"


class EditionDecision(enum.StrEnum):
    """Who placed a file among the editions of a document.

    `PERSON` on a file in no group means somebody looked at it and said that it
    is not an edition of anything, so a name pattern leaves it alone.
    """

    PERSON = "person"
    PATTERN = "pattern"


class RAGDocument(TimestampMixin, Base):
    """Tracks ingested documents with processing status."""

    __tablename__ = "rag_documents"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    collection_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    filesize: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    filetype: Mapped[str] = mapped_column(String(20), nullable=False)
    storage_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    parsed_content_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Which file this row tracks, as the ingest addressed it: `gdrive://<id>`,
    # `s3://bucket/key`, or an absolute path for a local or CLI sync. An upload
    # has no address - its only name is a basename, which two different files can
    # share - so it stores none (#996).
    #
    # `Text`, because an address has no length this can promise: an S3 key alone
    # reaches 1024 bytes before the scheme and bucket are added, and a filesystem
    # path reaches 4096. A `String(n)` here is a truncation error on a file that
    # used to ingest fine.
    #
    # The index is a **hash** index for the same reason. Equality is the only way
    # this column is ever read - `discard_failed` and nothing else - and a btree
    # refuses a key over about 2700 bytes at insert time, which would turn a long
    # path into the error the `Text` was chosen to avoid.
    source_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Which sync sources list this document is `RAGDocumentClaim`'s, a row per
    # source: two sources feeding one collection can both list an address, and
    # one of them no longer listing it is not reason enough to remove it (#1879).

    writer_kind: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=VectorWriterKind.DOCUMENT,
        server_default=VectorWriterKind.LEGACY_UNKNOWN,
    )

    __table_args__ = (
        CheckConstraint(
            "writer_kind IN ('document', 'operator', 'legacy_unknown')", name="writer_kind"
        ),
        CheckConstraint(
            "document_group_id IS NULL OR "
            "(edition_label IS NOT NULL AND edition_position IS NOT NULL)",
            name="grouped_has_edition",
        ),
        CheckConstraint("edition_decided_by IN ('person', 'pattern')", name="edition_decided_by"),
        Index("rag_documents_source_path_idx", "source_path", postgresql_using="hash"),
        # What every search asks: the grouped files of the bases it reads.
        Index(
            "rag_documents_grouped_idx",
            "knowledge_base_id",
            "document_group_id",
            postgresql_where=text("document_group_id IS NOT NULL"),
        ),
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=DocumentStatus.PROCESSING
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Which `parse-document` job the current preview parse is: written when a parse
    # starts and required to settle it, so a job a retry has replaced cannot end
    # the parse that replaced it.
    parse_dispatch: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    vector_document_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # A collection's configuration changes; a document does not get re-parsed
    # when it does. Without these columns "why is this one chunked differently"
    # has no answer, and a per-upload override would be invisible the moment the
    # request that carried it finished.
    #
    # `ingestion_config` is the *resolved* configuration - the collection's,
    # with the upload's override already applied. `ingestion_override` is what
    # the uploader asked to differ, and is null when they asked for nothing.
    ingestion_config: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    ingestion_progress: Mapped[IngestionProgressSnapshot | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    ingestion_override: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    # The Docling Serve task a parse of this document is waiting on, so a retry
    # polls it instead of submitting the file again. Null when none is running.
    # Written and cleared by `app.services.rag.docling`.
    parser_task: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    # Problems that did not fail the ingest, as `IngestionWarnings`: how many
    # pictures could not be described. Null when there are none; written by every
    # completion and cleared by a retry.
    ingestion_warnings: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    # The model that described the images in this document, as `provider:model`.
    # Null means none did - either the configuration had image description off,
    # or the document predates this column. Stored resolved rather than as the
    # profile id, because a profile can be edited or deleted and what read this
    # document must not change when it is.
    image_description_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The pictures the last preview parse found, as `PictureRecord`s: where each is
    # drawn and what the model said. Null until a preview parse completes, and
    # cleared when another starts. Read by the upload preview only.
    parse_pictures: Mapped[list[dict[str, object]] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    # The embedding model this document's vectors were produced by, copied from
    # the collection at ingestion.
    embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Which part of the organization this document belongs to - the FA-039
    # dimension a retrieval may narrow on. Recorded on the row rather than passed
    # to the flow for the same reason the resolved ingestion configuration is:
    # the worker reads what this upload decided, and a parameter added to the
    # flow signature would be lost by a run queued before it existed. `None`
    # leaves the dimension absent on every chunk, which is what they all carried
    # before (#1777).
    organizational_unit: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    knowledge_base_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("knowledge_bases.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Who to notify about this document's outcome (#1598) - set from the
    # caller's AuthContext at upload time, an upload always has one. SET NULL:
    # deleting the uploader must not delete their document, only make its
    # completion/failure notification fall back to the collection's admins.
    initiated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # `use_alter`, because the topic points back at the document covering it.
    knowledge_gap_topic_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("knowledge_gap_topics.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
        index=True,
    )
    # Bumped by `retry_ingestion` at dispatch time, threaded through to
    # `complete_ingestion`/`fail_ingestion` as an explicit parameter rather than
    # read back from this column at settlement (#1598). `retry_ingestion`
    # reparses the same document id, so without a counter a second failure
    # would share its predecessor's notification dedup key
    # `(doc_id, ingestion_attempt)` and be silently suppressed by the unique
    # constraint - exactly when a person most wants to hear the retry failed
    # too. Reading this column back at settlement, instead of carrying the
    # dispatched value through the call, would let a slow attempt that
    # finishes after a newer retry has already bumped it settle under the
    # newer attempt's number; `complete_ingestion`/`fail_ingestion` reject a
    # settlement whose passed attempt no longer matches this column.
    ingestion_attempt: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    # Which document this file is an edition of, and where in its order. Null for
    # a file in no group, which is always searched. A label and a position left
    # behind by a deleted group mean nothing.
    document_group_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("rag_document_groups.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    edition_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    edition_position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # An `EditionDecision`, null while nobody and no pattern has placed the file.
    edition_decided_by: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # It says what another file at its place says, which is searched instead.
    edition_is_duplicate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
