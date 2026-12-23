"""A document that a knowledge base holds in several editions."""

import uuid

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class RAGDocumentGroup(TimestampMixin, Base):
    """The files of one knowledge base that are editions of one document.

    Which files, and in which order, is on `rag_documents`: `document_group_id`,
    `edition_label` and `edition_position`. A search leaves out every edition but
    the last one that has searchable chunks. File names do not decide this - a
    person does, or a name pattern somebody turned on for the base.
    """

    __tablename__ = "rag_document_groups"
    __table_args__ = (
        # Deferrable so that one statement can swap two names; still checked at its end.
        UniqueConstraint(
            "knowledge_base_id",
            "name",
            name="rag_document_groups_knowledge_base_id_name_key",
            deferrable=True,
            initially="IMMEDIATE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    def __repr__(self) -> str:
        return f"<RAGDocumentGroup(id={self.id}, name={self.name!r})>"
