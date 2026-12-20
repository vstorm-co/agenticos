"""Deployment signing keys for organization MCP member assertions."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class McpIdentityKey(Base):
    __tablename__ = "mcp_identity_keys"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    public_jwk: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    sealed_private_key: Mapped[str] = mapped_column(Text, nullable=False)
    secret_key_version: Mapped[int] = mapped_column(Integer, nullable=False)
    active_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    publish_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        return f"<McpIdentityKey(id={self.id})>"
