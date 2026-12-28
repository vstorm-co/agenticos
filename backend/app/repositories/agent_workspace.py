"""Data access for agent workspaces."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

from pydantic_ai_backends import FileData, StateBackend
from sqlalchemy import (
    Select,
    String,
    and_,
    cast,
    false,
    func,
    inspect,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer
from sqlalchemy.orm.attributes import set_committed_value

from app.db.models.agent_run import AgentRun
from app.db.models.agent_workspace import AgentWorkspace
from app.db.models.conversation import Conversation, Message
from app.db.models.project import Project
from app.schemas.workspace import RunWorkspaceOrigin


async def get_by_key(
    db: AsyncSession, *, organization_id: UUID, scope_key: str
) -> AgentWorkspace | None:
    result = await db.execute(
        select(AgentWorkspace).where(
            AgentWorkspace.organization_id == organization_id,
            AgentWorkspace.scope_key == scope_key,
        )
    )
    return result.scalar_one_or_none()


_WITHOUT_DOCUMENT = (
    defer(AgentWorkspace.files, raiseload=True),
    defer(AgentWorkspace.file_digests, raiseload=True),
)
"""Leave out the stored document, which can be as large as the storage cap, from metadata reads."""


def file_digests(
    files: Mapping[str, FileData],
    *,
    stored: Mapping[str, FileData] | None = None,
    stored_digests: Mapping[str, str | None] | None = None,
) -> dict[str, str | None]:
    """The sha256 of each file's bytes, as a run reading it through `StateBackend` gets them.

    A path whose content and encoding equal the stored ones keeps its stored
    digest, so a write hashes only the files it changed.
    """
    stored = stored or {}
    stored_digests = stored_digests or {}
    digests: dict[str, str | None] = {}
    for path, data in files.items():
        before = stored.get(path)
        if (
            before is not None
            and path in stored_digests
            and before["content"] == data["content"]
            and before.get("encoding") == data.get("encoding")
        ):
            digests[path] = stored_digests[path]
            continue
        try:
            digests[path] = sha256(StateBackend(files={path: data}).read_bytes(path)).hexdigest()
        except ValueError:
            digests[path] = None
    return digests


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID | None,
    scope: str,
    scope_key: str,
    backend: str,
    project_id: UUID | None = None,
    conversation_id: UUID | None = None,
    owner_ref: str | None = None,
    connection_id: UUID | None = None,
    files: dict[str, Any] | None = None,
    recovery_of_id: UUID | None = None,
) -> AgentWorkspace:
    """The workspace under this key - the one created here, or one created first.

    Two first opens of one key at once - two teammates the first to work in a
    project - both find no row and both insert. The unique key decides, and the
    one that loses takes the row the other wrote rather than failing its request.
    """
    await db.execute(
        pg_insert(AgentWorkspace)
        .values(
            id=uuid4(),
            organization_id=organization_id,
            agent_id=agent_id,
            project_id=project_id,
            conversation_id=conversation_id,
            owner_ref=owner_ref,
            scope=scope,
            scope_key=scope_key,
            backend=backend,
            connection_id=connection_id,
            files=files,
            file_digests=None if files is None else file_digests(files),
            recovery_of_id=recovery_of_id,
            bytes_total=0,
            version=0,
            last_used_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(constraint="uq_agent_workspace_scope")
    )
    # Inserted here or there, the key now names exactly one row.
    result = await db.execute(
        select(AgentWorkspace).where(
            AgentWorkspace.organization_id == organization_id,
            AgentWorkspace.scope_key == scope_key,
        )
    )
    return result.scalar_one()


async def save_files(
    db: AsyncSession,
    *,
    workspace: AgentWorkspace,
    files: dict[str, Any],
    directories: list[str],
    bytes_total: int,
) -> AgentWorkspace:
    """Store the document this run produced, bumping the version.

    The version is written unconditionally rather than compared: the caller is a
    `finally` block finishing a run, and refusing to save because somebody else
    saved first would lose the turn's work to protect a turn that already
    finished.

    Comparing it is the *service's* job, and it does it before calling this -
    `_flush_state` re-reads the committed row and, when another run stored one
    since, hands over this run's changes merged onto it. See
    :class:`~app.db.models.agent_workspace.AgentWorkspace.version` for which scopes
    can reach the race at all.
    """
    workspace.file_digests = file_digests(
        files, stored=workspace.files, stored_digests=workspace.file_digests
    )
    workspace.files = files
    workspace.directories = directories
    workspace.bytes_total = bytes_total
    workspace.version += 1
    workspace.last_used_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(workspace)
    return workspace


async def record_session(
    db: AsyncSession, *, workspace: AgentWorkspace, session_id: str | None
) -> AgentWorkspace:
    """Record the host session this workspace is, or `None` once it is gone."""
    workspace.session_id = session_id
    await db.flush()
    await db.refresh(workspace)
    return workspace


async def touch(db: AsyncSession, *, workspace: AgentWorkspace) -> AgentWorkspace:
    """Record that a run opened this workspace without changing its files."""
    workspace.last_used_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(workspace)
    return workspace


async def mark_used(db: AsyncSession, *, workspace_id: UUID) -> None:
    """Record that a run used this workspace and changed none of its files.

    An `UPDATE` by id rather than :func:`touch`, which needs the row loaded -
    and loading it reads the whole stored document to write one timestamp.
    """
    await db.execute(
        update(AgentWorkspace)
        .where(AgentWorkspace.id == workspace_id)
        .values(last_used_at=datetime.now(UTC))
    )


def _active_project_workspaces(organization_id: UUID) -> Select[AgentWorkspace]:
    return (
        select(AgentWorkspace)
        .join(Project, Project.id == AgentWorkspace.project_id)
        .where(
            AgentWorkspace.organization_id == organization_id,
            Project.organization_id == organization_id,
            AgentWorkspace.recovery_of_id.is_(None),
            AgentWorkspace.backend == Project.backend,
            or_(
                Project.sandbox_connection_id.is_(None),
                AgentWorkspace.connection_id == Project.sandbox_connection_id,
            ),
            AgentWorkspace.scope_key.endswith(
                func.replace(
                    cast(func.coalesce(Project.workspace_generation, Project.id), String), "-", ""
                )
            ),
        )
    )


async def get_for_project(
    db: AsyncSession, *, organization_id: UUID, project_id: UUID
) -> AgentWorkspace | None:
    """The active generation's container, most recently used where a move left two."""
    result = await db.execute(
        _active_project_workspaces(organization_id)
        .where(Project.id == project_id)
        .order_by(AgentWorkspace.last_used_at.desc().nulls_last())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def tracked_file_digests(
    db: AsyncSession, *, organization_id: UUID, project_id: UUID, paths: Sequence[str]
) -> dict[str, str | None] | None:
    """The stored digests of these paths in the project's stored workspace.

    A path left out is not a file there now. `None` for a workspace last written
    before digests were kept, which has to be read instead. One statement, which reads
    `file_digests` and never the files themselves.
    """
    entry = func.jsonb_each(AgentWorkspace.file_digests).table_valued("key", "value")
    tracked = (
        select(func.jsonb_object_agg(entry.c.key, entry.c.value, type_=JSONB))
        .where(entry.c.key.in_(paths))
        .correlate(AgentWorkspace)
        .scalar_subquery()
    )
    row = (
        await db.execute(
            _active_project_workspaces(organization_id)
            .where(Project.id == project_id, Project.backend == "state")
            .order_by(AgentWorkspace.last_used_at.desc().nulls_last())
            .limit(1)
            .with_only_columns(tracked, AgentWorkspace.file_digests.is_(None))
        )
    ).one_or_none()
    if row is None:
        return {}
    digests, unknown = row
    return None if unknown else dict(digests or {})


async def active_for_projects(
    db: AsyncSession, *, organization_id: UUID, project_ids: Sequence[UUID]
) -> dict[UUID, AgentWorkspace]:
    """Metadata only, batched for the conversation's project origin picker."""
    if not project_ids:
        return {}
    result = await db.execute(
        _active_project_workspaces(organization_id)
        .where(Project.id.in_(project_ids))
        .options(*_WITHOUT_DOCUMENT)
        .order_by(AgentWorkspace.last_used_at.desc().nulls_last())
    )
    rows: dict[UUID, AgentWorkspace] = {}
    for row in result.scalars():
        if row.project_id is not None:
            rows.setdefault(row.project_id, row)
    return rows


async def list_for_project(
    db: AsyncSession, *, organization_id: UUID, project_id: UUID
) -> list[AgentWorkspace]:
    """Every container a project has had: one per sandbox connection it was opened on."""
    result = await db.execute(
        select(AgentWorkspace).where(
            AgentWorkspace.organization_id == organization_id,
            AgentWorkspace.project_id == project_id,
        )
    )
    return list(result.scalars().all())


async def kept_for_conversation(
    db: AsyncSession, *, organization_id: UUID, conversation_id: UUID
) -> AgentWorkspace | None:
    """The workspace a conversation's runs work in: its own, or its project's.

    A run in a project chat keeps its files on the project's container, which
    names no conversation, so a lookup by conversation alone found nothing and
    the chat's files panel and usage meter said the chat had no workspace.
    """
    project_id = await db.scalar(
        select(Conversation.project_id).where(
            Conversation.id == conversation_id, Conversation.organization_id == organization_id
        )
    )
    if project_id is not None:
        project = await get_for_project(db, organization_id=organization_id, project_id=project_id)
        if project is not None:
            return project
    rows = await list_for_conversation(
        db, organization_id=organization_id, conversation_id=conversation_id
    )
    return next((row for row in rows if row.recovery_of_id is None), None)


async def list_for_conversation(
    db: AsyncSession,
    *,
    organization_id: UUID,
    conversation_id: UUID,
    include_personal_coding: bool = False,
) -> list[AgentWorkspace]:
    query = select(AgentWorkspace).where(
        AgentWorkspace.organization_id == organization_id,
        AgentWorkspace.conversation_id == conversation_id,
    )
    if not include_personal_coding:
        query = query.where(AgentWorkspace.coding_account_id.is_(None))
    result = await db.execute(query)
    return list(result.scalars().all())


async def get(
    db: AsyncSession, workspace_id: UUID, *, organization_id: UUID
) -> AgentWorkspace | None:
    """One workspace, inside its organization.

    Scoped for the reason every lookup here is: the files in it are whatever
    somebody uploaded to a chat, and an unguessable id is not an access control.
    """
    result = await db.execute(
        select(AgentWorkspace).where(
            AgentWorkspace.id == workspace_id,
            AgentWorkspace.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def for_session(
    db: AsyncSession, *, organization_id: UUID, session_id: str
) -> list[AgentWorkspace]:
    """Recorded containers of this tenant with this provider-assigned session id."""
    result = await db.execute(
        select(AgentWorkspace).where(
            AgentWorkspace.organization_id == organization_id,
            AgentWorkspace.session_id == session_id,
            AgentWorkspace.recovery_of_id.is_(None),
        )
    )
    return list(result.scalars().all())


async def count_on_connection(db: AsyncSession, *, connection_id: UUID) -> int:
    """How many workspaces were opened on a connection."""
    result = await db.execute(
        select(func.count())
        .select_from(AgentWorkspace)
        .where(AgentWorkspace.connection_id == connection_id)
    )
    return result.scalar_one()


async def list_for_organization(db: AsyncSession, *, organization_id: UUID) -> list[AgentWorkspace]:
    result = await db.execute(
        select(AgentWorkspace)
        .where(AgentWorkspace.organization_id == organization_id)
        .order_by(AgentWorkspace.last_used_at.desc().nullslast())
    )
    return list(result.scalars().all())


async def project_recovery_candidates(
    db: AsyncSession, *, organization_id: UUID
) -> list[AgentWorkspace]:
    """Tenant-local recovery metadata; the service must authorize each project.

    Ordinary project files stay on their project page. Recovery copies also
    need a discoverable home in Documents when a project mutation returns 409.
    """
    result = await db.execute(
        select(AgentWorkspace)
        .where(
            AgentWorkspace.organization_id == organization_id,
            AgentWorkspace.project_id.is_not(None),
            AgentWorkspace.recovery_of_id.is_not(None),
        )
        .options(*_WITHOUT_DOCUMENT)
    )
    return list(result.scalars().all())


async def list_for_reader(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID | None,
    see_all: bool,
    workspace_ids: Sequence[UUID] | None = None,
    readable_conversation_id: UUID | None = None,
) -> list[AgentWorkspace]:
    """The workspaces one person may see, most recently used first.

    `see_all` is for a caller holding `connections:manage`: org-wide agent,
    channel, user and run workspaces. Conversation-scoped rows still require the
    caller to be in that conversation (same as `_may_read`), so operators do not
    see private-chat titles they cannot open (F-203).

    Everybody else sees the workspaces they are actually part of, and the three
    predicates are the three ways a person reaches one:

    - `owner_ref` matching them, which is a `user`-scoped workspace of their own;
    - a workspace belonging to a conversation of theirs, which covers `conversation`
      scope and the `run` rows that outlive a crash;
    - an `agent`-scoped workspace of an agent they have talked to. Deliberately
      "have talked to" rather than "could open": that scope shares one workspace
      across an agent's users, and the chat panel already shows those files to
      anybody in a conversation with it. Being *able* to open the agent is a wider
      claim, and this listing is not the place to widen it.

    `channel` scope is absent from all three, which is correct rather than an
    oversight: it is keyed on a Slack or Telegram chat, so the people sharing it
    are identified by that platform and not by a row in `users`. It is visible to
    an operator only.
    """
    # A project's container is listed on the project's own page, to whoever the
    # project is shared with - not here, where a workspace is one agent's.
    query = select(AgentWorkspace).where(
        AgentWorkspace.organization_id == organization_id, AgentWorkspace.project_id.is_(None)
    )
    if workspace_ids is not None:
        query = query.where(
            or_(
                AgentWorkspace.id.in_(workspace_ids),
                AgentWorkspace.conversation_id == readable_conversation_id
                if readable_conversation_id is not None
                else false(),
            )
        )
    from app.db.models.coding_account import CodingAccount

    personal_owner = select(CodingAccount.id).where(
        CodingAccount.organization_id == organization_id,
        CodingAccount.user_id == user_id,
    )
    query = query.where(
        or_(
            AgentWorkspace.coding_account_id.is_(None),
            AgentWorkspace.coding_account_id.in_(personal_owner)
            if user_id is not None
            else false(),
        )
    )
    if see_all:
        # Operators see org-wide agent/channel/user/run workspaces, but not
        # colleagues' private conversation workspaces: `_may_read` sends those
        # through ConversationService, which has no connections:manage branch
        # (F-203). Listing them would disclose titles the read-by-id then refuses.
        mine = (
            select(Conversation.id).where(Conversation.user_id == user_id)
            if user_id is not None
            else None
        )
        query = query.where(
            or_(
                AgentWorkspace.scope != "conversation",
                AgentWorkspace.conversation_id.in_(mine) if mine is not None else false(),
                AgentWorkspace.conversation_id == readable_conversation_id
                if readable_conversation_id is not None
                else false(),
            )
        )
    else:
        if user_id is None:
            # An anonymous caller is part of no conversation, so the honest answer
            # is nothing at all - never the organization's whole listing.
            return []
        mine = select(Conversation.id).where(Conversation.user_id == user_id)
        # Through `messages`, because a conversation is not had with one agent -
        # the picker can be changed mid-thread, which is why `agent_id` is on the
        # message and not on the conversation.
        my_agents = (
            select(Message.agent_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Conversation.user_id == user_id, Message.agent_id.is_not(None))
        )
        query = query.where(
            or_(
                AgentWorkspace.owner_ref == str(user_id),
                AgentWorkspace.conversation_id.in_(mine),
                AgentWorkspace.conversation_id == readable_conversation_id
                if readable_conversation_id is not None
                else false(),
                and_(AgentWorkspace.scope == "agent", AgentWorkspace.agent_id.in_(my_agents)),
            )
        )
    # The stored files are left behind (#2248): a stored workspace's whole content
    # is that column, up to `SANDBOX_STATE_MAX_BYTES` each, and a listing of every
    # workspace a person can see read all of it to show a page of 25 - or, for an
    # access check, none. `files_for` reads it for the rows that need it.
    result = await db.execute(
        query.options(*_WITHOUT_DOCUMENT).order_by(AgentWorkspace.last_used_at.desc().nullslast())
    )
    return list(result.scalars().all())


async def load_files(db: AsyncSession, rows: Sequence[AgentWorkspace]) -> None:
    """Read the stored files `list_for_reader` left out, for the stored rows among these.

    One query for all of them. A row whose column is already loaded is not read
    again, and the column is set as loaded, so nothing marks the row changed.
    """
    pending = {
        row.id: row for row in rows if row.backend == "state" and "files" in inspect(row).unloaded
    }
    if not pending:
        return
    result = await db.execute(
        select(AgentWorkspace.id, AgentWorkspace.files).where(AgentWorkspace.id.in_(pending))
    )
    for workspace_id, files in result.tuples().all():
        set_committed_value(pending[workspace_id], "files", files)


async def delete(db: AsyncSession, *, workspace: AgentWorkspace) -> None:
    await db.delete(workspace)
    await db.flush()


async def lock_project_files(db: AsyncSession, *, project_id: UUID, organization_id: UUID) -> None:
    """Refresh and lock the stored snapshot before a person's file mutation.

    Runs flush under the same row lock, so a rename/edit cannot pass its checks
    against one snapshot then overwrite a newer committed document.
    """
    await db.execute(
        select(AgentWorkspace)
        .where(
            AgentWorkspace.project_id == project_id,
            AgentWorkspace.organization_id == organization_id,
            AgentWorkspace.scope == "project",
        )
        .execution_options(populate_existing=True)
        .with_for_update()
    )


async def list_personal_coding(
    db: AsyncSession,
    *,
    organization_id: UUID | None = None,
    user_id: UUID | None = None,
    account_id: UUID | None = None,
    agent_id: UUID | None = None,
) -> list[AgentWorkspace]:
    """Bounded teardown selection, before its owning account or conversation cascades."""
    from app.db.models.coding_account import CodingAccount

    if organization_id is None and user_id is None and account_id is None and agent_id is None:
        raise ValueError("Personal coding cleanup requires an owner, account or organization")
    query = select(AgentWorkspace).join(
        CodingAccount,
        CodingAccount.id == AgentWorkspace.coding_account_id,
    )
    if organization_id is not None:
        query = query.where(AgentWorkspace.organization_id == organization_id)
    if user_id is not None:
        query = query.where(CodingAccount.user_id == user_id)
    if account_id is not None:
        query = query.where(CodingAccount.id == account_id)
    if agent_id is not None:
        query = query.where(AgentWorkspace.agent_id == agent_id)
    return list((await db.execute(query)).scalars().all())


async def count_personal_coding(
    db: AsyncSession, *, organization_id: UUID, account_id: UUID
) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(AgentWorkspace)
        .where(
            AgentWorkspace.organization_id == organization_id,
            AgentWorkspace.coding_account_id == account_id,
        )
    )
    return result.scalar_one()


async def bind_personal_coding(
    db: AsyncSession,
    *,
    workspace: AgentWorkspace,
    account_id: UUID,
    conversation_id: UUID,
) -> None:
    workspace.coding_account_id = account_id
    workspace.conversation_id = conversation_id
    await db.flush()


async def initialize_personal_coding(
    db: AsyncSession,
    *,
    workspace: AgentWorkspace,
    source_revision: str,
) -> None:
    workspace.coding_source_revision = source_revision
    await db.flush()


async def recorded_origins(
    db: AsyncSession, *, organization_id: UUID, conversation_id: UUID, limit: int = 101
) -> list[RunWorkspaceOrigin]:
    """Distinct actual file origins, most recently used first, without loading run transcripts."""
    entries = func.jsonb_array_elements(AgentRun.workspace_origins).table_valued("value").lateral()
    kind = func.jsonb_extract_path_text(entries.c.value, "kind")
    workspace_id = func.jsonb_extract_path_text(entries.c.value, "workspace_id")
    project_id = func.jsonb_extract_path_text(entries.c.value, "project_id")
    seen = func.max(AgentRun.created_at)
    result = await db.execute(
        select(kind, workspace_id, project_id)
        .select_from(AgentRun)
        .join(entries, true())
        .where(
            AgentRun.organization_id == organization_id, AgentRun.conversation_id == conversation_id
        )
        .group_by(kind, workspace_id, project_id)
        .order_by(seen.desc())
        .limit(limit)
    )
    return [
        RunWorkspaceOrigin.model_validate(
            {"kind": row[0], "workspace_id": row[1], "project_id": row[2]}
        )
        for row in result.all()
    ]


async def record_live_session(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    organization_id: UUID,
    scope_key: str,
    connection_id: UUID,
    initial_session_id: str | None,
    session_id: str,
) -> bool:
    """Publish an idle provision only if it did not lose its original workspace."""
    from sqlalchemy import or_, update

    previous = (
        AgentWorkspace.session_id.is_(None)
        if initial_session_id is None
        else AgentWorkspace.session_id == initial_session_id
    )
    identity = await db.scalar(
        update(AgentWorkspace)
        .where(
            AgentWorkspace.id == workspace_id,
            AgentWorkspace.organization_id == organization_id,
            AgentWorkspace.scope_key == scope_key,
            AgentWorkspace.connection_id == connection_id,
            or_(previous, AgentWorkspace.session_id == session_id),
        )
        .values(session_id=session_id)
        .returning(AgentWorkspace.id)
    )
    return identity is not None
