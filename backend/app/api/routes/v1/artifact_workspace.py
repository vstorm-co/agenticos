"""Authoring is only available to authenticated console members."""

from collections.abc import AsyncGenerator
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api.deps import (
    ArtifactStreamScope,
    Auth,
    DBSession,
    limit_app_upload,
    limit_record_comment,
    require,
)
from app.api.routes.v1._artifact_bytes import app_file_response
from app.core.exceptions import BadRequestError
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
    TemplateCreate,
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
async def create_draft(ctx: Auth, db: DBSession, data: DraftCreate | TemplateCreate) -> Any:
    """Create a private draft from supplied source or a readable published template.

    A template copies only referenced attachments. Copying attachments from
    an editor's local working copy requires edit access to the source App.
    """
    return await ArtifactWorkspace(db).create(ctx, data)


@router.get("/{artifact_id}/template", response_model=DraftCreate, response_model_exclude_none=True)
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


# routes-helper: Bound the raw multipart stream before Starlette spools file parts.
async def _upload_body(request: Request, maximum: int) -> AsyncGenerator[bytes]:
    # Starlette's max_part_size bounds form fields only. Bound the raw stream
    # too, even without Content-Length, allowing room for multipart headers.
    remaining = maximum + 65536
    async for chunk in request.stream():
        remaining -= len(chunk)
        if remaining < 0:
            raise BadRequestError(
                message="App file exceeds the upload limit", details={"limit": maximum}
            )
        yield chunk


@router.post(
    "/{artifact_id}/files",
    response_model=AppFileRead,
    status_code=201,
    dependencies=[Depends(limit_app_upload)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def upload_app_file(artifact_id: UUID, ctx: Auth, db: DBSession, request: Request) -> Any:
    """Upload one attachment as an editor. The draft must still insert its reference.

    At most six upload requests per member and thirty per organization per minute.
    """
    workspace = ArtifactWorkspace(db)
    # A FastAPI File parameter would consume the body before authorization.
    await workspace.editable(ctx, artifact_id)
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "multipart/form-data":
        raise BadRequestError(message="Expected a multipart App file")
    maximum = file_limit()
    parser = MultiPartParser(
        request.headers, _upload_body(request, maximum), max_files=1, max_fields=0
    )
    try:
        form = await parser.parse()
    except MultiPartException as exc:
        raise BadRequestError(message="Send a single App file") from exc
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise BadRequestError(message="Missing App file")
        if file.size is None or file.size > maximum:
            raise BadRequestError(
                message="App file exceeds the upload limit", details={"limit": maximum}
            )
        name = file.filename or ""
        data = await file.read(maximum + 1)
    finally:
        await form.close()
    return await workspace.add_file(ctx, artifact_id, name, data)


@router.get(
    "/{artifact_id}/files/{file_id}",
    response_class=Response,
    response_model=None,
)
async def get_draft_file(
    artifact_id: UUID,
    file_id: UUID,
    ctx: Auth,
    db: DBSession,
    scope: ArtifactStreamScope,
    cover: bool = False,
    range_header: str | None = Header(default=None, alias="Range"),
) -> Any:
    """Preview a working-copy file as an editor, optionally just the PDF cover."""
    file = await ArtifactWorkspace(db).file(ctx, artifact_id, file_id, cover=cover)
    return await app_file_response(file, range_header, scope=scope, caller=str(ctx.user_id))
