"""One agent workspace, and who it belongs to.

A workspace is scratch space an agent reads and writes between turns. What makes
it a row rather than a detail of whichever backend holds the files is that the
platform - not the backend - knows the answers to the two questions that matter:
*whose is it*, and *when may it be deleted*.

`sandboxd` sees a session id and a tenant label. It cannot know that the
conversation behind that id was deleted, that the member who owns it left the
organization, or that a dashboard wants to say "conversation X of agent Y"
rather than print a hex string. Parsing those back out of the session id would
make the id a schema, and the first change to it a silent data loss.

For the `state` backend the row is also the storage: `files` is the document
`StateBackend` produces, which is JSON precisely so it can live here. For a
container-backed one it is bookkeeping beside a workspace the service holds, and
`files` stays null.
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import JsonValue
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class AgentWorkspace(Base, TimestampMixin):
    """The files an agent keeps, and the identity they are keyed on."""

    __tablename__ = "agent_workspaces"
    __table_args__ = (
        # The scope key already encodes the organization, but the constraint
        # names it anyway: a unique index on the key alone would make a
        # cross-tenant collision a database error instead of an impossibility,
        # and "impossible" is the property worth having.
        UniqueConstraint("organization_id", "scope_key", name="uq_agent_workspace_scope"),
        # The target of tenant-bound foreign keys, such as a sandbox preview's.
        UniqueConstraint("organization_id", "id", name="uq_agent_workspace_org_id"),
        ForeignKeyConstraint(
            ["organization_id", "coding_account_id"],
            ["coding_accounts.organization_id", "coding_accounts.id"],
            name="fk_agent_workspace_coding_account_tenant",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "coding_account_id IS NULL OR (scope = 'user' AND backend = 'service' "
            "AND owner_ref IS NOT NULL AND conversation_id IS NOT NULL AND project_id IS NULL)",
            name="ck_agent_workspace_personal_coding_private",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    """The agent whose workspace this is; `None` for a project's, which every agent
    answering in the project shares and no one agent owns."""
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    """The project this is the container of, for a project-scoped one. A deleted
    project takes its files with it."""
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    """The chat this workspace belongs to, for a conversation-scoped one.

    `CASCADE` rather than `SET NULL`: the files were produced inside that
    conversation and are shown as part of it, so a deleted conversation takes
    them with it. Leaving them orphaned would keep a user's uploads after they
    deleted the thread that held them.
    """

    owner_ref: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    """Whose workspace it is, for a user-scoped one.

    A string rather than a foreign key because not every surface's caller is a
    row in `users` - a Slack member id and a Telegram number are both legitimate
    answers here. Attribution only; the scope key hashes this rather than
    embedding it.
    """

    coding_account_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    """The personal account owning a resumable coding workspace, never a credential."""
    coding_source_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """The initial source snapshot, kept stable while this named session continues."""

    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    backend: Mapped[str] = mapped_column(String(16), nullable=False)

    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("sandbox_connections.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    """Which registered connection holds this workspace, when it is not `state`.

    Recorded rather than re-derived, because the questions asked of it later have
    no spec in hand: listing a conversation's files, and purging the sandbox when
    the conversation is deleted. `SET NULL` on purpose - forgetting a host must
    not delete the record of what an agent did on it.
    """

    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """The host session this container-backed workspace is, once one was opened.

    Recorded at the close of the run that opened it, not when the row is created:
    a set value means "a session exists on the host", which is what the next run
    attaches to - so a purged session surfaces as unavailable rather than being
    silently replaced by an empty one - and what deleting the conversation purges.
    `None` before the first session, and again after one was found gone. Kept as
    its own column because what the host was told is a fact about the past, and
    re-deriving it after the key format changes would reach the wrong session.
    """

    files: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    """The `state` backend's document, or null for a backend that holds its own.

    JSONB and not text: it is a JSON document by construction - the library
    stores content that is not valid UTF-8 as base64 for exactly this reason -
    and storing it as a blob would give up every query a dashboard might want.
    """

    file_digests: Mapped[dict[str, str | None] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    """The sha256 (hex) of each file's bytes in `files`, by path, maintained on every write.

    Postgres reads a JSONB value whole, so a question about one path asked of
    `files` reads every file stored beside it. This answers "is the file still
    what a run read" without that. Null for a backend that holds its own files
    and for a document last written before digests were kept, and null for one path
    whose stored base64 does not decode.
    """

    directories: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    """The directories the `state` document created, beside `files`.

    A directory holding a file exists anyway; this keeps one `make_dir` made, or
    one the agent emptied - as the library persists a document. Null for a row
    from before it was kept, which loads as none created.
    """

    filesystem_metadata: Mapped[dict[str, JsonValue] | None] = mapped_column(JSONB, nullable=True)
    """POSIX metadata for stored Project files; content remains in `files`.

    Absent entries retain the stored filesystem's normal defaults. Container
    files use their own filesystem metadata instead of this document.
    """

    bytes_total: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    """Size of `files`, maintained on write so a cap can be enforced without
    measuring the document on every read."""

    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    """Bumped on every flush, and compared against on the next one.

    A run loads the document at `open` and stores it at `finish`, so two runs
    holding one workspace is a read-modify-write race. Refusing the second write
    would lose a finished turn's work, and storing it whole erased whatever the
    first had written in between. So a flush that finds the version moved stores
    only what its run changed from the document it loaded, path by path, over
    the one now stored - see `SandboxWorkspaceService._merged`. A path both runs
    changed keeps the later write and is logged as `workspace_flush_conflict`.

    Where the race happens is not where the socket's guard is. `agent_session`
    refuses a second turn on a socket while one is in flight, which covers
    `conversation` scope in web chat - one socket, one turn - and none of the
    scopes whose purpose is sharing:

    * `project` - a project's teammates, each in a chat of their own.
    * `agent` - one workspace across every user of the agent, so two people
      chatting at once are two sockets and two runs.
    * `channel` - a Slack or Telegram chat, where two mentions arrive through the
      router and never touch that guard.
    * `user` - one person on web and on Slack at the same time.
    """

    recovery_of_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agent_workspaces.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    """A rejected merge's snapshot, deleted whenever its source is deleted.

    Kept as a relation, never inferred from the display key: user erasure and
    source deletion must also remove a copy committed while they were waiting.
    """

    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<AgentWorkspace(id={self.id}, scope={self.scope}, "
            f"backend={self.backend}, key={self.scope_key})>"
        )
