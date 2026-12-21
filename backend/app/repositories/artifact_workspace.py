"""Working copies, presence and reviews scoped to a verified App and its tenant."""

from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import Integer, LargeBinary, Uuid, column, delete, func, literal, select, values
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.locks import LockScope, hold_subject
from app.db.models.artifact import Artifact
from app.db.models.artifact_workspace import (
    ArtifactComment,
    ArtifactFile,
    ArtifactPresence,
    ArtifactRevision,
)
from app.db.models.user import User
from app.schemas.artifact_workspace import Collaborator

# Bound the per-App storage cost of the rolling autosave history.
MAX_REVISIONS = 50
HISTORY_BYTES = 16 * 1024 * 1024


async def head_number(db: AsyncSession, app: Artifact, base_id: UUID | None) -> int:
    """The effective revision for polling, without loading the draft body."""
    from sqlalchemy import case

    stmt = (
        select(
            case(
                (
                    ArtifactRevision.base_version_id.is_not_distinct_from(base_id),
                    ArtifactRevision.revision,
                ),
                else_=0,
            )
        )
        .where(
            ArtifactRevision.organization_id == app.organization_id,
            ArtifactRevision.artifact_id == app.id,
        )
        .order_by(ArtifactRevision.revision.desc())
        .limit(1)
    )
    return await db.scalar(stmt) or 0


async def revision(
    db: AsyncSession, app: Artifact, number: int | None = None
) -> ArtifactRevision | None:
    stmt = select(ArtifactRevision).where(
        ArtifactRevision.organization_id == app.organization_id,
        ArtifactRevision.artifact_id == app.id,
    )
    if number is not None:
        stmt = stmt.where(ArtifactRevision.revision == number)
    return await db.scalar(stmt.order_by(ArtifactRevision.revision.desc()).limit(1))


async def history(db: AsyncSession, app: Artifact) -> list[ArtifactRevision]:
    from sqlalchemy.orm import defer

    result = await db.scalars(
        select(ArtifactRevision)
        .options(defer(ArtifactRevision.content))
        .where(
            ArtifactRevision.organization_id == app.organization_id,
            ArtifactRevision.artifact_id == app.id,
        )
        .order_by(ArtifactRevision.revision.desc())
        .limit(MAX_REVISIONS)
    )
    return list(result)


class DraftUsage(NamedTuple):
    apps: int
    size: int
    prune_through: int | None


async def locked_draft_usage(
    db: AsyncSession, organization_id: UUID, artifact_id: UUID | None, incoming_bytes: int
) -> DraftUsage:
    """Project the retained history before creating an App or changing its draft.

    Count a first edit of a published App too. The organization lock covers all
    draft writes through commit. Updates already hold the individual App lock.
    """
    await hold_subject(db, LockScope.ARTIFACT_DRAFTS_PER_ORG, organization_id)
    tenant = ArtifactRevision.organization_id == organization_id
    size = func.octet_length(ArtifactRevision.content)
    other_apps = select(
        func.count(ArtifactRevision.artifact_id.distinct()), func.coalesce(func.sum(size), 0)
    ).where(tenant)
    retained = incoming_bytes
    prune_through = None
    if artifact_id is not None:
        other_apps = other_apps.where(ArtifactRevision.artifact_id != artifact_id)
        history = await db.execute(
            select(ArtifactRevision.revision, size)
            .where(tenant, ArtifactRevision.artifact_id == artifact_id)
            .order_by(ArtifactRevision.revision.desc())
        )
        for rank, (number, length) in enumerate(history, start=2):
            if rank > MAX_REVISIONS or retained + length > HISTORY_BYTES:
                prune_through = number
                break
            retained += length
    count, used = (await db.execute(other_apps)).one()
    return DraftUsage(count + 1, used + retained, prune_through)


async def append(db: AsyncSession, item: ArtifactRevision, *, prune_through: int | None) -> None:
    """Apply the admitted revision and its planned eviction in one transaction."""
    if prune_through is not None:
        await db.execute(
            delete(ArtifactRevision).where(
                ArtifactRevision.organization_id == item.organization_id,
                ArtifactRevision.artifact_id == item.artifact_id,
                ArtifactRevision.revision <= prune_through,
            )
        )
    db.add(item)
    await db.flush()


async def heartbeat(
    db: AsyncSession, app: Artifact, user_id: UUID, position: int | None, *, show_members: bool
) -> list[Collaborator]:
    now = datetime.now(UTC)
    scope = (
        ArtifactPresence.organization_id == app.organization_id,
        ArtifactPresence.artifact_id == app.id,
    )
    await db.execute(
        delete(ArtifactPresence).where(
            *scope, ArtifactPresence.seen_at < now - timedelta(seconds=18)
        )
    )
    await db.execute(
        insert(ArtifactPresence)
        .values(
            organization_id=app.organization_id,
            artifact_id=app.id,
            user_id=user_id,
            seen_at=now,
            position=position,
        )
        .on_conflict_do_update(
            index_elements=["organization_id", "artifact_id", "user_id"],
            set_={"seen_at": now, "position": position},
        )
    )
    rows = await db.execute(
        select(User.id, User.full_name, User.email, User.avatar_url, ArtifactPresence.position)
        .join(ArtifactPresence, ArtifactPresence.user_id == User.id)
        .where(*scope, User.id != user_id)
        .order_by(User.id)
        .limit(50)
    )
    return [
        Collaborator(
            id=u,
            name=(name or email) if show_members else "",
            avatar_url=url if show_members else None,
            position=pos,
        )
        for u, name, email, url, pos in rows
    ]


async def comment(db: AsyncSession, app: Artifact, comment_id: UUID) -> ArtifactComment | None:
    return await db.scalar(
        select(ArtifactComment)
        .where(
            ArtifactComment.organization_id == app.organization_id,
            ArtifactComment.artifact_id == app.id,
            ArtifactComment.id == comment_id,
        )
        .with_for_update()
    )


async def thread(db: AsyncSession, app: Artifact, version_id: UUID | None) -> list[ArtifactComment]:
    scope = (
        ArtifactComment.organization_id == app.organization_id,
        ArtifactComment.artifact_id == app.id,
        ArtifactComment.version_id == version_id,
    )
    rows = list(
        await db.scalars(
            select(ArtifactComment)
            .where(*scope)
            .order_by(ArtifactComment.created_at.desc(), ArtifactComment.id.desc())
            .limit(500)
        )
    )
    # A busy thread can push its root outside the window. Keep the same tenant and version.
    missing = {row.parent_id for row in rows if row.parent_id} - {row.id for row in rows}
    if missing:
        rows.extend(
            await db.scalars(
                select(ArtifactComment)
                .where(*scope, ArtifactComment.id.in_(missing), ArtifactComment.parent_id.is_(None))
                .order_by(ArtifactComment.created_at.desc(), ArtifactComment.id.desc())
            )
        )
    rows.reverse()
    return rows


async def add_comment(db: AsyncSession, item: ArtifactComment) -> None:
    db.add(item)
    await db.flush()
    await db.refresh(item)


class FileUsage(NamedTuple):
    app_bytes: int
    organization_bytes: int
    organization_files: int


async def locked_file_usage(db: AsyncSession, app: Artifact) -> FileUsage:
    """Serialize admissions across Apps until the inserting transaction commits.

    Take the lock in a separate statement so the usage query sees the previous
    uploader's commit under READ COMMITTED. No payload leaves PostgreSQL here.
    """
    await hold_subject(db, LockScope.ARTIFACT_FILES_PER_ORG, app.organization_id)
    size = func.octet_length(ArtifactFile.data) + func.coalesce(
        func.octet_length(ArtifactFile.cover), 0
    )
    result = await db.execute(
        select(
            func.coalesce(func.sum(size).filter(ArtifactFile.artifact_id == app.id), 0),
            func.coalesce(func.sum(size), 0),
            func.count(),
        ).where(ArtifactFile.organization_id == app.organization_id)
    )
    app_bytes, org_bytes, count = result.one()
    return FileUsage(app_bytes, org_bytes, count)


async def referenced_file_usage(
    db: AsyncSession, organization_id: UUID, source_id: UUID, ids: set[UUID]
) -> tuple[int, int]:
    """Count immutable attachments and their covers without fetching the payloads."""
    size = func.octet_length(ArtifactFile.data) + func.coalesce(
        func.octet_length(ArtifactFile.cover), 0
    )
    row = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(size), 0)).where(
                ArtifactFile.organization_id == organization_id,
                ArtifactFile.artifact_id == source_id,
                ArtifactFile.id.in_(ids),
            )
        )
    ).one()
    return row[0], row[1]


async def copy_files(
    db: AsyncSession, source_id: UUID, destination: Artifact, replacements: dict[UUID, UUID]
) -> int:
    """Copy the selected rows entirely within PostgreSQL, including PDF covers."""
    pairs = values(column("old_id", Uuid), column("new_id", Uuid), name="refs").data(
        list(replacements.items())
    )
    rows = (
        select(
            ArtifactFile.organization_id,
            literal(destination.id),
            pairs.c.new_id,
            ArtifactFile.name,
            ArtifactFile.mime,
            ArtifactFile.data,
            ArtifactFile.cover,
        )
        .select_from(ArtifactFile)
        .join(pairs, ArtifactFile.id == pairs.c.old_id)
        .where(
            ArtifactFile.organization_id == destination.organization_id,
            ArtifactFile.artifact_id == source_id,
        )
    )
    result = await db.scalars(
        insert(ArtifactFile)
        .from_select(
            ["organization_id", "artifact_id", "id", "name", "mime", "data", "cover"], rows
        )
        .returning(ArtifactFile.id)
    )
    return len(result.all())


async def add_file(db: AsyncSession, file: ArtifactFile) -> None:
    db.add(file)
    await db.flush()


class FileKey(NamedTuple):
    organization_id: UUID
    artifact_id: UUID
    file_id: UUID
    cover: bool


async def file_metadata(db: AsyncSession, key: FileKey) -> tuple[str, int] | None:
    """Check the exact attachment without fetching either binary payload."""
    field = ArtifactFile.cover if key.cover else ArtifactFile.data
    query = select(ArtifactFile.name, func.octet_length(field, type_=Integer())).where(
        ArtifactFile.organization_id == key.organization_id,
        ArtifactFile.artifact_id == key.artifact_id,
        ArtifactFile.id == key.file_id,
        field.is_not(None),
    )
    row = (await db.execute(query)).one_or_none()
    return None if row is None else (row[0], row[1])


async def file_chunk(db: AsyncSession, key: FileKey, offset: int, length: int) -> bytes | None:
    """PostgreSQL bytea offsets start at one. Only the requested span crosses the wire."""
    field = ArtifactFile.cover if key.cover else ArtifactFile.data
    query = select(func.substr(field, offset + 1, length, type_=LargeBinary())).where(
        ArtifactFile.organization_id == key.organization_id,
        ArtifactFile.artifact_id == key.artifact_id,
        ArtifactFile.id == key.file_id,
    )
    return await db.scalar(query)
