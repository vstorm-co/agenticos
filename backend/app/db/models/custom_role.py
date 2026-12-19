"""An organization's own role: a name for a set of permissions from the catalog.

The six built-in roles live in code (`ROLE_PERMS`) and never change. A custom role
is a row: Owner and Admin compose it from :class:`app.core.permissions.Perm` at any
scope, never wider than they hold themselves and never with the permissions in
`NOT_IN_CUSTOM_ROLES`. A membership, an invitation, a directory or Discord mapping
and the deployment's default role point at it by id, each with `ON DELETE
RESTRICT`, so the database refuses to delete a role somebody still holds or is
still being handed.

Editing one changes access for everyone holding it from their next request: the
permissions are read with the membership, never copied onto it.
"""

import uuid

from sqlalchemy import ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class CustomRole(Base, TimestampMixin):
    """One organization's named set of permissions."""

    __tablename__ = "custom_roles"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    permissions: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False, default=dict)
    """`{permission: scope}`, e.g. `{"agents:view": "all", "budgets:manage": "all"}`."""

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        Index("uq_custom_role_org_name", "organization_id", func.lower(name), unique=True),
    )

    def __repr__(self) -> str:
        return f"<CustomRole(id={self.id}, org={self.organization_id}, name={self.name})>"
