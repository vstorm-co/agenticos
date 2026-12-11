"""A picture description kept for one document, so a retry does not pay for it again."""

import uuid
from datetime import datetime

from sqlalchemy import CHAR, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RAGImageDescription(Base):
    """What a model said about one picture of one document.

    Keyed by the picture's bytes (`image_sha256`), the model that described it and
    a hash of the prompt and model settings, so a changed model or prompt never
    reads an old answer. The row belongs to its document and goes with it: a
    description is never shared between two documents, and a document that no
    longer holds the picture loses the row at the end of the parse that noticed.
    Only a non-empty answer is stored; a failed or empty one is asked for again.
    """

    __tablename__ = "rag_image_descriptions"
    __table_args__ = (
        UniqueConstraint(
            "rag_document_id",
            "image_sha256",
            "model",
            "settings_hash",
            name="uq_rag_image_descriptions_key",
        ),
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
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    settings_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<RAGImageDescription(document={self.rag_document_id}, sha={self.image_sha256[:8]})>"
        )
