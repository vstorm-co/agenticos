"""The agent's runtime note store - a short-lived session per operation.

A run must not read or write memory on the session it runs on. Holding that
session across a model call is the idle-in-transaction the budget baseline opens
its own session to avoid (#12), and `autoflush` would turn a later read into a
flush of a half-written row. So each function here opens its own session with
`get_db_context` - the pattern `embeddings_for_collection` uses to reach the
database mid-run - does one operation, and lets the context manager commit and
close it. That is also why a note written in a run that later fails still
persists: the write committed on its own session the moment it was made, which is
what a memory is supposed to do.

Every function takes one `owner_key`, because a run touches exactly one store -
the conversation's own. Which one that is, is decided in
`app.agents.memory_scope` and never here.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.memory_keys import PERSON_PREFIX, is_person_key
from app.db.locks import LockScope, hold_subject, hold_subject_shared
from app.db.models.agent_run import AgentRun
from app.db.models.user import User
from app.db.session import get_db_context
from app.repositories import audit_log_repo, memory_claim, memory_repo


@dataclass(frozen=True)
class MemoryFileIndexEntry:
    """One row of the runtime listing - enough to decide whether to read the body."""

    name: str
    description: str | None
    kind: str


async def list_files(
    *, organization_id: UUID, agent_id: UUID, owner_key: str, limit: int = 200
) -> list[MemoryFileIndexEntry]:
    """The store's notes, detached from the session."""
    async with get_db_context() as db:
        rows = await memory_repo.list_for_owner(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            owner_key=owner_key,
            limit=limit,
            include_content=False,
        )
        return [
            MemoryFileIndexEntry(name=row.name, description=row.description, kind=row.kind)
            for row in rows
        ]


async def read_file(
    *, organization_id: UUID, agent_id: UUID, owner_key: str, name: str
) -> str | None:
    """One note's body by name, or None when the store holds no such name."""
    snapshot = await read_file_revision(
        organization_id=organization_id,
        agent_id=agent_id,
        owner_key=owner_key,
        name=name,
    )
    return None if snapshot is None else snapshot[0]


async def read_file_revision(
    *, organization_id: UUID, agent_id: UUID, owner_key: str, name: str
) -> tuple[str, datetime] | None:
    """Read the body and its revision together, for an optimistic edit."""
    async with get_db_context() as db:
        row = await memory_repo.get_by_name(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            owner_key=owner_key,
            name=name,
        )
        return None if row is None else (row.content, row.updated_at or row.created_at)


async def person_still_exists(db: AsyncSession, owner_key: str) -> bool:
    """Whether this note has somebody to be about, under the erasure's own lock.

    Only asked of a `person:` key; a room outlives every member of it. The lock
    is what makes the answer hold: `PersonalDataService.purge` takes the same one
    before it reads the table, so this either runs before the deletion - and the
    purge removes the note - or after it, and finds no row. Without it both
    transactions read a live account and the note survives the person (#1421).

    A key that is not a UUID is left alone rather than refused: the value space
    is `app.core.memory_keys`, and inventing a refusal here for a shape that
    module does not produce would be a second answer to the same question.
    """
    user_id = _person_of(owner_key)
    if user_id is None:
        return True
    await hold_subject(db, LockScope.PERSONAL_DATA_PER_USER, user_id)
    return await db.scalar(select(exists().where(User.id == user_id))) or False


def _person_of(owner_key: str) -> UUID | None:
    if not is_person_key(owner_key):
        return None
    try:
        return UUID(owner_key.removeprefix(PERSON_PREFIX))
    except ValueError:
        return None


class ErasedDuringRun(Exception):
    """The run no longer has evidence that its memory view is current."""


async def refuse_if_erased_during_run(
    db: AsyncSession, *, owner_key: str, agent_id: UUID | None, run_id: UUID | None
) -> None:
    """Raise `ErasedDuringRun` when this store was erased after the run started.

    A run admitted before "forget me", or before its agent's memory was cleared,
    still holds the conversation it read - and a run parked on an approval resumes
    long after. Writing from it would put back what the person was told is gone.
    `agent_id` is the agent whose store is written, which a delegate sharing its
    parent's run need not share with the run; `None` for a store no agent holds.
    Called after `person_still_exists`, whose lock the erasure takes too, and holds
    the shared side of the agent's memory lock, which clearing the agent takes
    whole. A write with no run has no start to compare against and is not refused.
    """
    if agent_id is not None:
        await hold_subject_shared(db, LockScope.MEMORY_PER_AGENT, agent_id)
    if run_id is None:
        return
    run = (
        await db.execute(
            select(AgentRun.organization_id, AgentRun.started_at, AgentRun.memory_snapshot).where(
                AgentRun.id == run_id
            )
        )
    ).one_or_none()
    if run is None or run.started_at is None:
        return
    if await audit_log_repo.memory_erased_since(
        db,
        organization_id=run.organization_id,
        user_id=_person_of(owner_key),
        agent_id=agent_id,
        since=run.started_at,
        snapshot=run.memory_snapshot,
    ):
        raise ErasedDuringRun


class NoteObjectUnavailable(Exception):
    """The object is absent or belongs to a different memory scope."""


class NotesFull(Exception):
    """The body would take the person's own notes past their allowance."""


async def refuse_past_allowance(
    db: AsyncSession, *, organization_id: UUID, owner_key: str, content: str
) -> None:
    """Raise `NotesFull` when `content` does not fit in a person's notes.

    The allowance a person's own saves are held to, counted the same way: every
    body and every earlier body the history keeps. An agent's note about a person
    is one of theirs, so its writes count too, or they fill the room and the
    person's own saves are refused (#3959 review). Called after
    `person_still_exists`, under the person's lock a save takes. A room's notes
    are nobody's and are not counted.
    """
    if not is_person_key(owner_key):
        return
    from app.services.memory import facade

    used = await memory_repo.personal_note_chars(
        db, organization_id=organization_id, owner_key=owner_key
    )
    if used + len(content) > facade.MAX_PERSONAL_NOTE_CHARS:
        raise NotesFull


async def write_file(
    *,
    organization_id: UUID,
    agent_id: UUID,
    owner_key: str,
    name: str,
    content: str,
    description: str | None,
    kind: str,
    run_id: UUID | None,
    object_id: UUID | None = None,
) -> bool:
    """Create a new note. False when the name is already taken in that store.

    A collision is reported rather than silently overwritten: overwriting is
    `edit_file`, a deliberately separate act, so the model cannot lose a note by
    reaching for the wrong verb.

    Raises:
        ErasedDuringRun: The store was erased after `run_id` started.
    """
    async with get_db_context() as db:
        if not await person_still_exists(db, owner_key):
            # Their account is being deleted, or is gone. `owner_key` has no
            # foreign key, so nothing else would have stopped this note from
            # being written about somebody who asked to be forgotten - and a
            # note that lands after the purge has read the table is personal
            # data the erasure reported as removed (#1421).
            return False
        await refuse_if_erased_during_run(db, owner_key=owner_key, agent_id=agent_id, run_id=run_id)
        if (
            object_id is not None
            and await memory_claim.get_object(
                db,
                organization_id=organization_id,
                object_id=object_id,
                scope_keys=[owner_key],
            )
            is None
        ):
            raise NoteObjectUnavailable
        # The write path is the one that sees a suppressed note, because the name
        # is taken in the database either way and a create that could not see it
        # would fail on the constraint with nothing useful to say. A suppressed
        # one is revived with the new content: what the person suppressed is
        # overwritten, and the row now holds something learned since (#1594).
        existing = await memory_repo.get_by_name(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            owner_key=owner_key,
            name=name,
            include_deactivated=True,
        )
        if existing is not None and existing.deactivated_at is None:
            return False
        await refuse_past_allowance(
            db, organization_id=organization_id, owner_key=owner_key, content=content
        )
        if existing is not None:
            # Conditional, not a read then a write: two concurrent calls can both
            # see the row as suppressed, and Postgres would serialize the updates
            # while telling both they had won - losing the note the first wrote.
            # The loser is told the name is taken, which is this function's
            # answer for a live one.
            return await memory_repo.revive_if_suppressed(
                db,
                file_id=existing.id,
                content=content,
                description=description,
                kind=kind,
                object_id=object_id,
            )
        try:
            await memory_repo.create(
                db,
                organization_id=organization_id,
                agent_id=agent_id,
                owner_key=owner_key,
                name=name,
                description=description,
                content=content,
                content_format="md",
                kind=kind,
                object_id=object_id,
            )
        except IntegrityError:
            # A concurrent write took the name between the check and this insert; the
            # unique index is the real guard, so report the name taken like a sequential
            # collision.
            await db.rollback()
            return False
        return True


class NoteChangedDuringRead(Exception):
    """A note no longer matches the revision the writer read."""


async def edit_file(
    *,
    organization_id: UUID,
    agent_id: UUID,
    owner_key: str,
    name: str,
    content: str,
    run_id: UUID | None,
    expected_revision: datetime | None = None,
) -> bool:
    """Replace an existing note's body. False when there is no such name.

    Raises:
        ErasedDuringRun: The store was erased after `run_id` started.
    """
    async with get_db_context() as db:
        if not await person_still_exists(db, owner_key):
            return False
        await refuse_if_erased_during_run(db, owner_key=owner_key, agent_id=agent_id, run_id=run_id)
        row = await memory_repo.get_by_name(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            owner_key=owner_key,
            name=name,
            for_update=True,
        )
        if expected_revision is not None and (
            row is None or (row.updated_at or row.created_at) != expected_revision
        ):
            raise NoteChangedDuringRead
        if row is None:
            return False
        if row.auto_update and expected_revision is None:
            raise NoteChangedDuringRead
        await refuse_past_allowance(
            db, organization_id=organization_id, owner_key=owner_key, content=content
        )
        await memory_repo.replace_content(db, file=row, content=content, changed_by="agent")
        return True


async def delete_file(
    *, organization_id: UUID, agent_id: UUID, owner_key: str, name: str, run_id: UUID | None
) -> bool:
    """Remove a note. False when there is no such name.

    Raises:
        ErasedDuringRun: The store was erased after `run_id` started, so a note of this
            name is one written since, which the run never read.
    """
    async with get_db_context() as db:
        if not await person_still_exists(db, owner_key):
            return False
        await refuse_if_erased_during_run(db, owner_key=owner_key, agent_id=agent_id, run_id=run_id)
        row = await memory_repo.get_by_name(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            owner_key=owner_key,
            name=name,
            for_update=True,
        )
        if row is None:
            return False
        await memory_repo.delete(db, row)
        return True
