"""A username the OIDC provider gave an account, and which account (#3736)."""

import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class OidcUsername(Base, TimestampMixin):
    """One `preferred_username`, exactly as sent, and the one account it may link.

    A Matrix homeserver that imports its localparts from this claim binds
    `@alice` to whoever registered as `alice` first, and keeps it there when the
    provider later renames that person or gives the name to somebody else. So a
    name never moves: a second account presenting it, or the holder presenting
    another name, leaves `user_id` empty, and an empty row links nobody. Deleting
    the holder empties it too, rather than freeing the name.
    """

    __tablename__ = "oidc_usernames"

    username: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )

    def __repr__(self) -> str:
        return f"<OidcUsername(username={self.username}, user_id={self.user_id})>"
