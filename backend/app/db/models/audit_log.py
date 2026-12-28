"""App admin audit log model (PostgreSQL/SQLAlchemy)."""

import uuid
from typing import Any

from sqlalchemy import BigInteger, Identity, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class AppAdminAuditLog(Base, TimestampMixin):
    """Records privileged actions performed by app admins or org owners."""

    __tablename__ = "app_admin_audit_logs"
    # The chain is read and verified per organization in `seq` order, so that pair
    # is the index the head-read (`ORDER BY seq DESC LIMIT 1`) and `audit-verify`
    # both walk.
    __table_args__ = (
        Index("app_admin_audit_logs_org_seq_idx", "organization_id", "seq"),
        Index(
            "ix_app_admin_audit_logs_target",
            "organization_id",
            "target_type",
            "target_id",
            "created_at",
        ),
        # MCP identity dispatch looks up whether a run already sent its assertion
        # to a connection; only those few audit rows are indexed (#4267).
        Index(
            "app_admin_audit_logs_mcp_identity_run_idx",
            "organization_id",
            "target_id",
            text("(details ->> 'run')"),
            postgresql_where=text("action = 'mcp_connection.identity_sent'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Null is "no session behind it", which three writers can mean: the approval
    # expiry sweep, settling what nobody decided, a workflow run's end stopping the
    # agent runs its steps parked on, and an operator command at the
    # deployment's shell (`rag-source-add`, `rag-source-remove`). The `action`
    # is what tells them apart; every authenticated path has a subject and
    # passes it.
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    # The administrator acting behind `actor_user_id`, when the two differ - an
    # impersonated session. Null on an ordinary request, where nobody is acting
    # as anybody else. This is what lets the trail answer "who was really acting"
    # rather than attributing an impersonated action to the person it was done to
    # (#943).
    impersonator_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    target_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    # A deployment-wide monotonic ordinal, so the chain has a deterministic order
    # even for two entries one transaction writes on the same `created_at`
    # (Postgres `now()` is transaction-stable and a uuid4 `id` cannot break the
    # tie). Mirrors `messages.ordinal`, the same problem #0027 solved.
    seq: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False, start=1, increment=1), nullable=False, unique=True
    )
    # Tamper evidence (#1622): each entry stores the previous entry's hash for its
    # organization, and its own hash over `prev_hash` concatenated with its
    # canonical fields. `prev_hash` is null for the first entry in an
    # organization's chain; a break is what `agenticos cmd audit-verify` reports.
    # A detection control, not a prevention one - an operator with the database
    # can still rewrite a row, but not without the recomputed hash diverging.
    # The chain catches an edited, reordered, inserted or interior-deleted entry;
    # the newest entries being dropped or a whole chain deleted leave the survivors
    # internally consistent, so those are caught instead by comparing against
    # `app_admin_audit_checkpoints`, the per-organization high-water mark (#1648).
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    def __repr__(self) -> str:
        return f"<AppAdminAuditLog(id={self.id}, action={self.action}, actor={self.actor_user_id})>"
