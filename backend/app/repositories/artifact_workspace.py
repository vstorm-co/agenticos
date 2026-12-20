"""Working copies, presence and reviews scoped to a verified App and its tenant."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.artifact import Artifact
from app.db.models.artifact_workspace import ArtifactComment, ArtifactPresence, ArtifactRevision
from app.db.models.user import User
from app.schemas.artifact_workspace import Collaborator

# Bound the per-App storage cost of the rolling autosave history.
MAX_REVISIONS = 50
HISTORY_BYTES = 16 * 1024 * 1024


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


async def append(db: AsyncSession, item: ArtifactRevision) -> None:
    """The service holds the parent row lock through revision numbering and eviction."""
    from sqlalchemy import func

    db.add(item)
    await db.flush()
    scope = (
        ArtifactRevision.organization_id == item.organization_id,
        ArtifactRevision.artifact_id == item.artifact_id,
    )
    sizes = await db.execute(
        select(ArtifactRevision.revision, func.octet_length(ArtifactRevision.content))
        .where(*scope)
        .order_by(ArtifactRevision.revision.desc())
    )
    total = 0
    for i, (n, size) in enumerate(sizes):
        total += size
        if i >= MAX_REVISIONS or (i > 0 and total > HISTORY_BYTES):
            await db.execute(delete(ArtifactRevision).where(*scope, ArtifactRevision.revision <= n))
            break


async def heartbeat(
    db: AsyncSession, app: Artifact, user_id: UUID, position: int | None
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
        Collaborator(id=u, name=name or email, avatar_url=url, position=pos)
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
    rows = await db.scalars(
        select(ArtifactComment)
        .where(
            ArtifactComment.organization_id == app.organization_id,
            ArtifactComment.artifact_id == app.id,
            ArtifactComment.version_id == version_id,
        )
        .order_by(ArtifactComment.created_at.desc(), ArtifactComment.id.desc())
        .limit(500)
    )
    return list(reversed(list(rows)))


async def add_comment(db: AsyncSession, item: ArtifactComment) -> None:
    db.add(item)
    await db.flush()
    await db.refresh(item)
