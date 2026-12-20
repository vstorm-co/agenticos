"""Authoring is only available to authenticated console members."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response, UploadFile

from app.api.deps import Auth, DBSession, limit_record_comment, require
from app.api.routes.v1._artifact_bytes import app_file_response
from app.core.permissions import Perm
from app.schemas.artifact import ArtifactDetail
from app.schemas.artifact_workspace import (
    AppFileRead,
    ChangeRead,
    CommentCreate,
    CommentPosted,
    DecideSuggestion,
    Discussion,
    DraftCreate,
    DraftRead,
    DraftWrite,
    PresenceInput,
    PublishDraft,
    ResolveComment,
    WorkspaceRead,
)
from app.services.artifact_discussion import ArtifactDiscussion
from app.services.artifact_files import file_limit
from app.services.artifact_workspace import ArtifactWorkspace

router = APIRouter()


@router.post(
    "/drafts",
    response_model=ArtifactDetail,
    dependencies=[Depends(require(Perm.ARTIFACTS_CREATE))],
    status_code=201,
)
async def create_draft(ctx: Auth, db: DBSession, data: DraftCreate) -> Any:
    """Create a private App with its first working copy and no public version."""
    return await ArtifactWorkspace(db).create(ctx, data)


@router.get("/{artifact_id}/template", response_model=DraftCreate)
async def template(ctx: Auth, db: DBSession, artifact_id: UUID) -> Any:
    """Copy the reader's served version without copying access or live connections."""
    return await ArtifactWorkspace(db).template(ctx, artifact_id)


@router.post("/{artifact_id}/workspace", response_model=WorkspaceRead)
async def poll(ctx: Auth, db: DBSession, artifact_id: UUID, data: PresenceInput) -> Any:
    """Update presence and fetch draft changes only when the editor is behind."""
    return await ArtifactWorkspace(db).poll(ctx, artifact_id, data)


@router.put("/{artifact_id}/draft", response_model=DraftRead)
async def save(ctx: Auth, db: DBSession, artifact_id: UUID, data: DraftWrite) -> Any:
    """Autosave the working copy. A stale, overlapping change returns 409."""
    return await ArtifactWorkspace(db).save(ctx, artifact_id, data)


@router.post("/{artifact_id}/draft/publish", response_model=ArtifactDetail)
async def publish(ctx: Auth, db: DBSession, artifact_id: UUID, data: PublishDraft) -> Any:
    """Publish only the selected working revision."""
    return await ArtifactWorkspace(db).publish(ctx, artifact_id, data)


@router.get("/{artifact_id}/revisions", response_model=list[ChangeRead])
async def history(ctx: Auth, db: DBSession, artifact_id: UUID) -> Any:
    """Recent saves by editors, newest first."""
    return await ArtifactWorkspace(db).history(ctx, artifact_id)


@router.get("/{artifact_id}/revisions/{number}", response_model=DraftRead)
async def revision(ctx: Auth, db: DBSession, artifact_id: UUID, number: int) -> Any:
    """The source at a specific save, for an editor comparing changes."""
    return await ArtifactWorkspace(db).revision(ctx, artifact_id, number)


@router.get("/{artifact_id}/comments", response_model=Discussion)
async def comments(
    ctx: Auth, db: DBSession, artifact_id: UUID, version_id: UUID | None = None
) -> Any:
    """List a publication's discussion, or private draft notes when no version is given."""
    return await ArtifactDiscussion(db).list_comments(ctx, artifact_id, version_id)


@router.post(
    "/{artifact_id}/comments",
    response_model=CommentPosted,
    dependencies=[Depends(limit_record_comment)],
    status_code=201,
)
async def post_comment(ctx: Auth, db: DBSession, artifact_id: UUID, data: CommentCreate) -> Any:
    """Add a thread or reply, optionally requesting a private suggestion from an agent."""
    return await ArtifactDiscussion(db).post(ctx, artifact_id, data)


@router.patch("/{artifact_id}/comments/{comment_id}", response_model=None, status_code=204)
async def resolve_comment(
    ctx: Auth, db: DBSession, artifact_id: UUID, comment_id: UUID, data: ResolveComment
) -> Any:
    """Resolve or reopen a thread independently of the suggested edit."""
    await ArtifactDiscussion(db).resolve(ctx, artifact_id, comment_id, data.resolved)


@router.post("/{artifact_id}/comments/{comment_id}/decision", response_model=DraftRead)
async def decide_suggestion(
    ctx: Auth, db: DBSession, artifact_id: UUID, comment_id: UUID, data: DecideSuggestion
) -> Any:
    """Accept a single unambiguous change into the draft, or reject it without editing."""
    return await ArtifactDiscussion(db).decide(ctx, artifact_id, comment_id, data)


@router.post("/{artifact_id}/files", response_model=AppFileRead, status_code=201)
async def upload_app_file(artifact_id: UUID, ctx: Auth, db: DBSession, file: UploadFile) -> Any:
    """Store an immutable attachment for an editor. The draft must still insert its reference."""
    return await ArtifactWorkspace(db).add_file(
        ctx, artifact_id, file.filename or "", await file.read(file_limit() + 1)
    )


@router.get("/{artifact_id}/files/{file_id}", response_class=Response, response_model=None)
async def get_draft_file(
    artifact_id: UUID,
    file_id: UUID,
    ctx: Auth,
    db: DBSession,
    cover: bool = False,
    range_header: str | None = Header(default=None, alias="Range"),
) -> Any:
    """Preview a working-copy file as an editor, optionally just the PDF cover."""
    name, data = await ArtifactWorkspace(db).file(ctx, artifact_id, file_id, cover=cover)
    return app_file_response(name, data, range_header)
