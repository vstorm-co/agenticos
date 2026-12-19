"""Session database model for tracking user sessions."""

import uuid
from datetime import UTC, datetime

from pydantic import JsonValue
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Session(Base):
    """User session model for tracking active login sessions."""

    __tablename__ = "sessions"
    __table_args__ = (
        # Every read of a user's sessions is "this user's, most recently used
        # first" - the devices list, its page count, and the admin drawer's
        # last-seen. Nothing prunes this table (a refresh deactivates the row it
        # used and inserts another), so on a long-lived account the leading
        # column alone left Postgres sorting a year of rows to answer with one
        # (#1256). `id` is in it because `last_used_at` ties on two sign-ins in
        # the same moment and the page order has to be total.
        Index(
            "sessions_user_id_last_used_at_idx",
            "user_id",
            sa_text("last_used_at DESC"),
            "id",
        ),
        # Partial: the column is null on every ordinary sign-in, and a full index
        # would carry the whole table for the cascade from a deleted administrator.
        Index(
            "sessions_impersonator_user_id_idx",
            "impersonator_user_id",
            postgresql_where=sa_text("impersonator_user_id IS NOT NULL"),
        ),
        # Partial for the same reason: null on every session that has never
        # rotated and on every impersonation row, and only ever read when a
        # refresh token matched no live session.
        Index(
            "sessions_previous_refresh_token_hash_idx",
            "previous_refresh_token_hash",
            postgresql_where=sa_text("previous_refresh_token_hash IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # No index of its own: the composite above leads on this column, so a
    # single-column one is a second index Postgres would never choose and every
    # insert would still maintain.
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    impersonator_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    """The administrator acting as `user_id`, or null for the person's own sign-in.

    Set, this row *is* an impersonation (#1044): the access token minted for it
    names the row in a `sid` claim and is refused the moment the row is ended or
    expired, which is what makes an impersonation revocable through the same
    machinery as any other session - `DELETE /sessions`, a password reset, the
    administrator's own "End impersonation". Cascades with the administrator,
    because a deleted administrator's impersonation should end with them.
    """
    mfa_method: Mapped[str | None] = mapped_column(String(8))
    """The verified method used by this session. Legacy sessions have no proof."""

    refresh_token_hash: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    """SHA-256 of the credential this row stands behind.

    The refresh token for a sign-in. For an impersonation, which has no refresh
    token - its window is the access token's own lifetime - it is the access
    token's, so the auth dependency can bind the token it was handed to the row
    the `sid` claim names rather than trusting the claim alone.
    """
    previous_refresh_token_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    """SHA-256 of the refresh token this row's last rotation spent.

    Rotation re-keys the row in place, so the spent token stops validating - its
    hash names no row. That is correct and it is silent: a stolen refresh token
    presented after the legitimate user has rotated fails exactly like a typo
    (#1519). Keeping the hash it replaced makes the difference readable, which is
    the reuse detection in RFC 6819 section 5.2.2.3: a refresh matching no live
    row but matching this one is a replay, and the chain ends.

    **One hash, not a history.** It catches the window the pattern is about - a
    thief racing the legitimate user right after a rotation. A token spent two
    rotations ago is not recognised; a full history would need a table of its own.

    Null on a session that has never rotated, and on every impersonation row.
    """
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    """When `previous_refresh_token_hash` was spent.

    Bounds the grace window in which the spent token may still refresh
    (`REFRESH_REUSE_GRACE_SECONDS`): a client whose refresh response was lost, or
    a second tab that raced the first, presents it seconds after the rotation, a
    replay minutes or days later. Null wherever `previous_refresh_token_hash` is.
    """
    push_preferences: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)
    """This sign-in's push privacy, muted conversations and expiring focus lease."""

    device_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    device_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    # Only this sign-in proved this mailbox. A different password session must
    # never inherit proof supplied by the real owner in another session.
    proved_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # How the person signed in to open it; null for a session opened on another's
    # word or before this was recorded. A rotation keeps it.
    sign_in_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    app_platform: Mapped[str | None] = mapped_column(String(16), nullable=True)
    """The AgenticOS app this session is signed in through - `macos`, `windows`,
    `linux`, `ios`, `android` - or null for a browser.

    Reported by the console page the app loads (`PUT /sessions/current/app`),
    because the app's requests carry its webview's User-Agent, which names the
    browser engine and not the app (#2305, #2097).
    """
    app_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    authenticated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    """When the person last proved who they are in this session: signing in, or
    confirming their password since.

    The sensitive account actions are allowed only shortly after it. Null on a row
    that never had that proof here - a device paired from another session, an
    impersonation, a session opened before this column existed - so those ask
    for it before such an action. A refresh rotates the row in place and leaves
    it as it was.
    """
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    user = relationship("User", back_populates="sessions", foreign_keys=[user_id])

    def __repr__(self) -> str:
        return f"<Session(id={self.id}, user_id={self.user_id}, device={self.device_name})>"


class SessionRefreshHistory(Base):
    """A refresh token a session has already rotated away, by its hash.

    A spent token presented again is a replay whichever generation it is from, so
    the chain keeps every hash it spent, not only the last. Kept for the longest a
    session can live, then swept.
    """

    __tablename__ = "session_refresh_history"

    token_hash: Mapped[str] = mapped_column(String(255), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    spent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    def __repr__(self) -> str:
        return f"<SessionRefreshHistory(session_id={self.session_id}, spent_at={self.spent_at})>"
