"""What indexing a document cost - embedding spend outside any agent run.

Agent runs record their cost on `agent_runs.cost_usd`, and that includes the
embeddings a knowledge search makes, because a run's ledger is metering while
it executes. Ingestion has no run: a document is embedded in a worker, on
nobody's conversation, and for months that spend was recorded nowhere - an
organization could embed unbounded volume under an exhausted budget, because
the monthly total only ever summed runs.

One row per model per metering window - a document upload, a connector sync -
rather than per API call. The unit someone reconciles against a bill is "what
did indexing this cost with which model", not "what did chunk 37 cost"; and a
window can spend in two models at once, because describing a scanned page is a
vision call and embedding it is not. Embedding diagnostic Tests use one window
per HTTP call so its receipt is durable before a retry checks the monthly cap.
"""

import uuid
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Integer, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class IngestionSpend(Base, TimestampMixin):
    __tablename__ = "ingestion_spend"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # Nullable: a local-directory sync run by an operator has no tenant to
    # bill. The row still exists - a total that quietly under-reports is worse
    # than one holding rows nobody claims - but it counts toward no
    # organization's budget.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
    )

    # SET NULL: deleting a document must not delete the record of what
    # indexing it cost. The spend still happened.
    rag_document_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("rag_documents.id", ondelete="SET NULL"),
        nullable=True,
    )

    improvement_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("improvement_runs.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Housekeeping attributes a knowledge base's embedding cost through this sync.
    sync_log_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("sync_logs.id", ondelete="SET NULL"),
        nullable=True,
    )

    model: Mapped[str] = mapped_column(String(128), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Non-zero for the image describer, whose output is the description it
    # writes; zero for embeddings, which only read.
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Numeric, not float: summed into the same monthly totals as run cost.
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(44, 12), nullable=False, default=Decimal(0))
    # True when the model had no price - the cost is then a floor.
    cost_is_partial: Mapped[bool] = mapped_column(nullable=False, default=False)

    # Declared here as well as in the migration: the integration tests build
    # the schema from the models, and the monthly lookup queries exactly this
    # shape - one organization, one window.
    __table_args__ = (
        # A retention delete of the parent finds these rows through it.
        Index(
            "ix_ingestion_spend_rag_document_id",
            "rag_document_id",
            postgresql_where=text("rag_document_id IS NOT NULL"),
        ),
        Index("ix_ingestion_spend_org_created", "organization_id", "created_at"),
        Index("ix_ingestion_spend_sync_log", "sync_log_id"),
    )

    def __repr__(self) -> str:
        return f"<IngestionSpend(org={self.organization_id}, cost=${self.cost_usd})>"
