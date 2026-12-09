"""One person's pinned table on the Tables home."""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class TablePin(Base, TimestampMixin):
    """A row per (person, table): a table kept at the top of their Tables home (#3900).

    The person's, as an agent pin is: a table is shared, and one member pinning
    it moves it for nobody else. A pin grants nothing - the home lists only what
    its reader may open, so a pin on a table whose access was withdrawn simply
    stops showing. `position` orders the pins; both keys cascade.
    """

    __tablename__ = "table_pins"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    table_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("virtual_tables.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (CheckConstraint("position >= 0", name="position"),)

    def __repr__(self) -> str:
        return f"<TablePin(user_id={self.user_id}, table_id={self.table_id})>"
