"""A status a person set by hand in one organization: Focus or Away (#3902).

One row per person per organization, keyed on both, because the same person can
be heads-down in one organization and free in another. A new status replaces the
old one. A status always ends (`until`); a row whose end has passed is simply not
read, so nothing has to sweep it, and the next status overwrites it.

Online or not is not stored here: that is Redis (`app.services.org_presence`).
The row cascades from the person and from the organization; a person removed
from the organization keeps the row until either goes, and the read filters on
membership, as `dashboard_layouts` does.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin

TEXT_LENGTH = 100
"""One line in the status popover and the hover card."""


class UserStatus(Base, TimestampMixin):
    """One person's Focus or Away in one organization, until it ends."""

    __tablename__ = "user_statuses"
    __table_args__ = (CheckConstraint("state IN ('focus', 'away')", name="state"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    text: Mapped[str | None] = mapped_column(String(TEXT_LENGTH), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<UserStatus(user={self.user_id}, org={self.organization_id}, "
            f"state={self.state}, until={self.until})>"
        )
