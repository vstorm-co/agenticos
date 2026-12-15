"""Individual RAG requests. Only the run and ingestion ledgers bill usage."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, LargeBinary, Numeric, Text
from sqlalchemy.orm import Mapped, mapped_column, query_expression

from app.db.base import Base

type RagOperation = Literal[
    "embedding",
    "search_embedding",
    "image_description",
    "vision",
    "embedding_probe",
    "query_expansion",
    "query_filters",
    "topic_embedding",
    "context_summary",
]


class RagModelCall(Base):
    __tablename__ = "rag_model_calls"
    __table_args__ = (
        Index("ix_rag_calls_org_time", "organization_id", "started_at", "id"),
        Index("ix_rag_calls_document", "document_id"),
        Index("ix_rag_calls_run", "run_id"),
        Index("ix_rag_calls_base", "knowledge_base_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    document_name: Mapped[str | None] = query_expression()
    document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("rag_documents.id", ondelete="CASCADE")
    )
    knowledge_base_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE")
    )
    run_id: Mapped[UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int]
    operation: Mapped[RagOperation] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    input_count: Mapped[int]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(44, 12))
    error: Mapped[str | None] = mapped_column(Text)
    truncated: Mapped[bool]
    # Deferring the compressed JSON keeps even a page of vision calls cheap to list.
    payload: Mapped[bytes] = mapped_column(LargeBinary, deferred=True, deferred_raiseload=True)
