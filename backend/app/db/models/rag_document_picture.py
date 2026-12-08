"""A picture found in a document and kept in file storage, so an agent can open it."""

import uuid
from datetime import datetime

from sqlalchemy import CHAR, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RAGDocumentPicture(Base):
    """One picture of one document whose description was indexed.

    The indexed text names the picture by this row's id
    (`<image_description id="...">`), and the knowledge capability's
    `view_picture` tool opens it by that id. Keyed by the picture's bytes within
    its document, so a retry or a reindex finds the picture it already stored.
    The row goes with its document; the file is removed by whoever deletes the
    document, from `storage_path`.
    """

    __tablename__ = "rag_document_pictures"
    __table_args__ = (
        UniqueConstraint("rag_document_id", "image_sha256", name="uq_rag_document_pictures_sha"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    rag_document_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("rag_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    image_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    page_num: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<RAGDocumentPicture(document={self.rag_document_id}, sha={self.image_sha256[:8]})>"
