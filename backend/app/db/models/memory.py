"""An agent's own notes, with subject-only corrections through personal memory.

Unlike a context file (a human-authored library row bound to many agents and
read-only to the model), a memory note is the agent's own: it writes and edits one
through a runtime tool or its subject adds it in the console, and it is addressed by the agent it belongs to plus the
owner it was written for, never bound by id.

The subject can create and correct their own notes with separate audit provenance. Other
people cannot author this store. `context` is shared standing knowledge; memory
is what the agent learned about its subject. An operator-authored memory store existed and went, along with the trust
tier it needed, because it was a second mechanism for the first feature's job
(#1470).

`owner_key` says whose the note is. `person:<user_id>` (or
`person:chan:<identity_id>` for a chat account with no app user) is one human
being; `room:<platform>:<chat_id>` is one group chat. It is `NOT NULL`: every note
belongs to somebody, so the uniqueness of a name within a store is plain SQL
uniqueness rather than the `NULLS NOT DISTINCT` an org store used to require.

The prefixes are built and read in `app.core.memory_keys` - a leaf module, because
importing one model from here runs the whole `app.db.models` package and reaches
the capability registry through it.

Who may *read* a note back is a different question, belonging to the run rather
than the row, and it lives in :class:`app.agents.audience.RunAudience`.
Keeping them apart is the whole design: one column answering both is what let a
note written in a private chat be read back aloud in a group channel, because
"this person's store" and "somewhere only this person is listening" had been
collapsed into a single value (#788).
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class AgentMemoryFile(Base, TimestampMixin):
    """One named note belonging to an agent, in one owner's store."""

    __tablename__ = "agent_memory_files"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # `person:…` or `room:…` - see the module docstring. Derived server-side from
    # who is listening to the run, never model-chosen.
    owner_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)

    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # A rendering hint - presentation, not behaviour, so it is not constrained.
    format: Mapped[str] = mapped_column(String(16), nullable=False, default="md")
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="note")

    manually_created: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default="false"
    )
    written_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    """When the *agent* last wrote this note's content.

    Not `updated_at`, which `TimestampMixin` advances on any write to the row -
    including the person suppressing or restoring it. Reading provenance off that
    made the page say an agent had written the note at the moment somebody
    silenced it, and moved the note to the top of their own listing for having
    been silenced (#1594 review).
    """

    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    """When the person whose store this is suppressed the note, or null.

    Their decision, not the agent's: a deactivated note is not listed, not read
    and not editable by any tool, so it stops reaching the model without being
    destroyed - which is what somebody wants who has found a note that is wrong
    or too personal and is not yet sure they want it gone (#1594).

    A `write_memory` under the same name *does* revive it, with the new content.
    That is not the suppression being undone: what the person suppressed is
    overwritten, and the row now holds something the agent has learned since. The
    alternative - a name permanently unusable by the agent - is a store that
    silently refuses to work and never says why.
    """

    object_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("memory_objects.id", ondelete="SET NULL"), index=True
    )
    auto_update: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    maintenance_source_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    maintenance_source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_agent_memory_files_org_id"),
        Index(
            "ix_agent_memory_files_auto_update",
            "organization_id",
            "agent_id",
            "owner_key",
            postgresql_where=auto_update.is_(true()) & deactivated_at.is_(None),
        ),
        UniqueConstraint(
            "organization_id",
            "agent_id",
            "owner_key",
            "name",
            name="uq_agent_memory_file_owner_name",
        ),
    )

    def __repr__(self) -> str:
        return f"<AgentMemoryFile(agent={self.agent_id}, owner={self.owner_key}, name={self.name})>"


class MemoryNoteRevision(Base):
    """The previous body and the action that replaced it, owned through its live note."""

    __tablename__ = "memory_note_revisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "note_id"],
            ["agent_memory_files.organization_id", "agent_memory_files.id"],
            name="fk_memory_note_revisions_note",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "changed_by IN ('agent', 'person', 'maintenance', 'restore')",
            name="memory_note_revision_changed_by",
        ),
        Index("ix_memory_note_revisions_order", "organization_id", "note_id", "replaced_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    note_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    changed_by: Mapped[str] = mapped_column(String(16), nullable=False)
    replaced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL")
    )

    def __repr__(self) -> str:
        return f"<MemoryNoteRevision(note={self.note_id}, by={self.changed_by})>"
