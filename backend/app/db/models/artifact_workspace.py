"""Private, bounded working copies and version-scoped discussions in Apps."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class ArtifactFile(Base, TimestampMixin):
    """Immutable bytes shared by the draft history and published versions of one App."""

    __tablename__ = "artifact_files"
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    artifact_id: Mapped[UUID] = mapped_column(
        ForeignKey("artifacts.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    cover: Mapped[bytes | None] = mapped_column(LargeBinary)

    def __repr__(self) -> str:
        return f"<ArtifactFile({self.artifact_id}, {self.id})>"


class ArtifactRevision(Base, TimestampMixin):
    """A working copy is never served by a public link or a version lookup."""

    __tablename__ = "artifact_revisions"
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    artifact_id: Mapped[UUID] = mapped_column(
        ForeignKey("artifacts.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Keep the observed ID even when retention prunes the base. NULL means a brand new App.
    base_version_id: Mapped[UUID | None]
    author_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    media_type: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    published: Mapped[bool] = mapped_column(Boolean, default=False)

    def __repr__(self) -> str:
        return f"<ArtifactRevision({self.artifact_id}, {self.revision})>"


class ArtifactComment(Base, TimestampMixin):
    """Comments anchor to one publication, or to the editors' private workspace."""

    __tablename__ = "artifact_comments"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.id", ondelete="CASCADE"))
    version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("artifact_versions.id", ondelete="CASCADE")
    )
    parent_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("artifact_comments.id", ondelete="CASCADE")
    )
    author_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # A private result handle. Omitted from every response except the asker's.
    request_id: Mapped[UUID | None] = mapped_column()
    agent_id: Mapped[UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)
    quote: Mapped[str] = mapped_column(Text)
    replacement: Mapped[str | None] = mapped_column(Text)
    decision: Mapped[str | None] = mapped_column(String(10))
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        Index(
            "ix_artifact_comments_thread",
            "organization_id",
            "artifact_id",
            "version_id",
            "created_at",
        ),
        CheckConstraint(
            "decision IS NULL OR (replacement IS NOT NULL AND decision IN ('accepted','rejected'))",
            name="ck_artifact_comment_decision",
        ),
    )

    def __repr__(self) -> str:
        return f"<ArtifactComment({self.id})>"


class ArtifactPresence(Base):
    """Only heartbeats from active editors are visible, with one cursor per user."""

    __tablename__ = "artifact_presence"
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    artifact_id: Mapped[UUID] = mapped_column(
        ForeignKey("artifacts.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    position: Mapped[int | None]

    def __repr__(self) -> str:
        return f"<ArtifactPresence({self.artifact_id}, {self.user_id})>"
