"""App editing, publication and review against PostgreSQL."""

from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.exceptions import AuthorizationError, BadRequestError, ConflictError, NotFoundError
from app.db.locks import LockScope, try_hold_subject
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import GrantLevel
from app.repositories import artifact_workspace as repo
from app.repositories import resource_grant_repo
from app.schemas.artifact_workspace import (
    CommentCreate,
    DecideSuggestion,
    DraftCreate,
    DraftWrite,
    PresenceInput,
    PublishDraft,
    TemplateCreate,
)
from app.services import artifact_files, artifact_workspace
from app.services.artifact_discussion import ArtifactDiscussion
from app.services.artifact_workspace import ArtifactWorkspace
from app.services.file_storage import LocalFileStorage
from tests.integration.virtual_table_support import ctx_for, make_org, make_user

pytestmark = pytest.mark.anyio


async def test_two_editors_one_publication_and_separate_review(
    db: AsyncSession, tmp_path: Path
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    colleague = await make_user(db)
    db.add(OrganizationMember(organization_id=org.id, user_id=colleague.id, role="viewer"))
    await db.flush()
    reader = ctx_for(colleague, org, "viewer")
    foreign = ctx_for(owner, await make_org(db, owner=owner))
    workspace = ArtifactWorkspace(db)
    review = ArtifactDiscussion(db)
    app = await workspace.create(
        ctx, DraftCreate(title="Plan", media_type="text/markdown", content="One. Two.")
    )
    assert app.visibility == "private" and app.current_version is None
    assert (await workspace.poll(ctx, app.id, PresenceInput())).draft is not None
    with pytest.raises(NotFoundError):
        await workspace.poll(foreign, app.id, PresenceInput())
    with pytest.raises(NotFoundError):
        await workspace.template(ctx, app.id)
    grant = await resource_grant_repo.upsert(
        db,
        organization_id=org.id,
        subject_user_id=colleague.id,
        resource_type="artifact",
        resource_id=app.id,
        level=GrantLevel.EDIT,
    )
    live = await workspace.poll(reader, app.id, PresenceInput(position=7))
    assert live.editors[0].id == owner.id
    a = await workspace.save(
        ctx, app.id, DraftWrite(revision=1, base_version_id=None, content="Start. Two.")
    )
    b = await workspace.save(
        reader, app.id, DraftWrite(revision=1, base_version_id=None, content="One. Finish.")
    )
    assert b.content == "Start. Finish."
    assert (await workspace.poll(ctx, app.id, PresenceInput(known=b))).draft is None
    with pytest.raises(ConflictError):
        await workspace.save(
            ctx, app.id, DraftWrite(revision=1, base_version_id=None, content="Next. Two.")
        )
    with pytest.raises(ConflictError):
        await workspace.publish(
            ctx, app.id, PublishDraft(revision=a.revision, base_version_id=None)
        )
    with patch("app.services.artifact.get_file_storage", return_value=LocalFileStorage(tmp_path)):
        published = await workspace.publish(
            ctx, app.id, PublishDraft(revision=b.revision, base_version_id=None)
        )
        assert published.current_version and published.current_version.number == 1
        version = published.current_version.id
        assert (await workspace.template(reader, app.id)).content == "Start. Finish."
        draft = await workspace.save(
            ctx,
            app.id,
            DraftWrite(
                revision=b.revision, base_version_id=version, content="Start. Finish. Private."
            ),
        )
        assert (await workspace.template(reader, app.id)).content == "Start. Finish."
        assert (await workspace.history(reader, app.id))[0].revision == draft.revision
        assert (await workspace.revision(ctx, app.id, 1)).content == "One. Two."
        grant.level = "read"
        await db.flush()
        with pytest.raises(NotFoundError):
            await workspace.poll(reader, app.id, PresenceInput())
        assert (await review.list_comments(reader, app.id, version)).access == "hidden"
        grant.discussion = "view"
        await db.flush()
        suggestion = CommentCreate(
            body="Use another word",
            version_id=version,
            quote="Finish",
            replacement="End",
            mentions=[owner.id],
        )
        with pytest.raises(AuthorizationError):
            await review.post(reader, app.id, suggestion)
        grant.discussion = "comment"
        await db.flush()
        posted = await review.post(reader, app.id, suggestion)
        assert not (await review.list_comments(reader, app.id, None)).comments
        with pytest.raises(AuthorizationError):
            await review.post(reader, app.id, CommentCreate(body="Private", version_id=None))
        await review.post(
            ctx, app.id, CommentCreate(version_id=version, parent_id=posted.id, body="Thanks")
        )
        action = DecideSuggestion(revision=draft.revision, base_version_id=version, accept=True)
        with pytest.raises(NotFoundError):
            await review.decide(reader, app.id, posted.id, action)
        changed = await review.decide(ctx, app.id, posted.id, action)
        assert changed.content == "Start. End. Private."
        assert (await workspace.template(reader, app.id)).content == b.content
        with pytest.raises(ConflictError):
            await review.decide(ctx, app.id, posted.id, action)
        await review.resolve(ctx, app.id, posted.id, True)
        notes = await review.list_comments(reader, app.id, version)
        assert len(notes.comments) == 2
        assert next(row for row in notes.comments if row.id == posted.id).resolved
        await review.resolve(reader, app.id, posted.id, False)
        second = await workspace.publish(
            ctx, app.id, PublishDraft(revision=changed.revision, base_version_id=version)
        )
        assert second.current_version and second.current_version.number == 2
        assert (await workspace.template(reader, app.id)).content == changed.content
        previous = await review.list_comments(ctx, app.id, version)
        assert next(row for row in previous.comments if row.id == posted.id).decision == "accepted"
        assert not (await review.list_comments(reader, app.id, version)).comments
        assert not (await review.list_comments(ctx, app.id, second.current_version.id)).comments
        await db.delete(grant)
        await db.flush()
        with pytest.raises(NotFoundError):
            await review.list_comments(reader, app.id, version)


@pytest.mark.security
async def test_template_copies_only_published_files_into_the_new_app(
    db: AsyncSession, tmp_path: Path
) -> None:
    owner = await make_user(db)
    ctx = ctx_for(owner, await make_org(db, owner=owner))
    foreign = ctx_for(owner, await make_org(db, owner=owner))
    workspace = ArtifactWorkspace(db)
    original = await workspace.create(
        ctx, DraftCreate(title="Report", media_type="text/markdown", content="Start")
    )
    app = await workspace.editable(ctx, original.id, lock=True)
    file = await artifact_files.store(db, app, "report.pdf", b"report", "application/pdf", b"cover")
    other = await artifact_files.store(db, app, "chart.png", b"chart", "image/png", None)
    draft = await workspace.save(
        ctx,
        app.id,
        DraftWrite(revision=1, base_version_id=None, content=f"{file.src} {other.src} {file.src}"),
    )
    with patch("app.services.artifact.get_file_storage", return_value=LocalFileStorage(tmp_path)):
        await workspace.publish(
            ctx, app.id, PublishDraft(revision=draft.revision, base_version_id=None)
        )
        await artifact_files.store(db, app, "unpublished.png", b"private", "image/png", None)
        request = TemplateCreate(template_id=app.id)
        with pytest.raises(NotFoundError):
            await workspace.create(foreign, request)
        clone = await workspace.create(ctx, request)
    assert clone.visibility == "private" and clone.current_version is None
    copied = await workspace.editable(ctx, clone.id)
    revision = await repo.revision(db, copied)
    assert revision is not None
    first, second, repeat = revision.content.split()
    assert first == repeat and first != second
    assert {first, second}.isdisjoint({file.src, other.src})
    usage = await repo.locked_file_usage(db, copied)
    assert usage.app_bytes == len(b"reportcoverchart") and usage.organization_files == 5
    key = repo.FileKey(ctx.organization_id, copied.id, UUID(first.removeprefix("app-file:")), False)
    assert await repo.file_chunk(db, key, 0, 20) == b"report"
    assert await repo.file_chunk(db, key._replace(cover=True), 0, 20) == b"cover"
    assert (
        await repo.file_chunk(
            db, key._replace(file_id=UUID(second.removeprefix("app-file:"))), 0, 20
        )
        == b"chart"
    )
    assert await repo.file_metadata(db, key._replace(artifact_id=app.id)) is None


async def test_app_files_share_capacity_only_within_their_organization(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await make_user(db)
    ctx = ctx_for(owner, await make_org(db, owner=owner))
    foreign = ctx_for(owner, await make_org(db, owner=owner))
    workspace = ArtifactWorkspace(db)
    source = DraftCreate(title="Plan", media_type="text/markdown", content="One.")
    first = await workspace.create(ctx, source)
    second = await workspace.create(ctx, source.model_copy(update={"title": "Notes"}))
    external = await workspace.create(foreign, source)
    await db.commit()

    monkeypatch.setattr(artifact_files, "MAX_ORGANIZATION_BYTES", 7)
    page = await workspace.editable(ctx, first.id, lock=True)
    await artifact_files.store(db, page, "plan.pdf", b"data", "application/pdf", b"png")
    async with AsyncSession(engine) as other:
        # A concurrent admission to another App must wait for these bytes to commit.
        assert not await try_hold_subject(
            other, LockScope.ARTIFACT_FILES_PER_ORG, ctx.organization_id
        )
        parallel = ArtifactWorkspace(other)
        independent = await parallel.editable(foreign, external.id, lock=True)
        await artifact_files.store(other, independent, "file.png", b"data", "image/png", None)
        await db.commit()
        target = await parallel.editable(ctx, second.id, lock=True)
        with pytest.raises(BadRequestError, match="Organization App file storage limit"):
            await artifact_files.store(other, target, "new.png", b"hi", "image/png", None)


async def test_draft_quota_covers_new_apps_and_retained_saves_across_sessions(
    db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await make_user(db)
    ctx = ctx_for(owner, await make_org(db, owner=owner))
    foreign = ctx_for(owner, await make_org(db, owner=owner))
    await db.commit()
    monkeypatch.setattr(artifact_workspace, "MAX_DRAFT_APPS_PER_ORG", 2)
    monkeypatch.setattr(artifact_workspace, "MAX_DRAFT_BYTES_PER_ORG", 8)
    workspace = ArtifactWorkspace(db)
    source = DraftCreate(title="Plan", media_type="text/markdown", content="ąą")
    first = await workspace.create(ctx, source)
    async with AsyncSession(engine) as other:
        assert not await try_hold_subject(
            other, LockScope.ARTIFACT_DRAFTS_PER_ORG, ctx.organization_id
        )
        parallel = ArtifactWorkspace(other)
        await parallel.create(foreign, source)
        await db.commit()
        second = await parallel.create(ctx, source.model_copy(update={"title": "Notes"}))
        with pytest.raises(BadRequestError, match="draft storage limit"):
            await parallel.create(ctx, source.model_copy(update={"content": ""}))
        change = DraftWrite(revision=1, base_version_id=None, content="abc")
        with pytest.raises(BadRequestError, match="draft storage limit"):
            await parallel.save(ctx, first.id, change)
        assert len(await parallel.history(ctx, first.id)) == 1
        # The next save replaces the full history. Only the retained bytes count.
        monkeypatch.setattr(repo, "HISTORY_BYTES", 4)
        assert (await parallel.save(ctx, first.id, change)).revision == 2
        assert [row.revision for row in await parallel.history(ctx, first.id)] == [2]
        assert [row.revision for row in await parallel.history(ctx, second.id)] == [1]
