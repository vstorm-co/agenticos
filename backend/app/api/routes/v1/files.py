"""File upload and download endpoints for chat attachments."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status

from app.api.deps import Auth, CurrentUser, FileUploadSvc, key_needs
from app.api.public_api import PUBLIC
from app.api.routes.v1._chat_file_bytes import chat_file_response
from app.core.exceptions import NotFoundError
from app.core.permissions import Perm
from app.schemas.file import FileInfo, FileUploadResponse
from app.services.file_upload import make_preview

router = APIRouter(prefix="/files", tags=["files"])


@router.post(
    "/upload",
    response_model=FileUploadResponse,
    status_code=status.HTTP_201_CREATED,
    # Public, for `file_ids` on `POST /agents/{id}/run`: the id this returns is
    # the only way an integration attaches a file to a run.
    dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))],
)
async def upload_file(
    file_upload_svc: FileUploadSvc,
    current_user: CurrentUser,
    ctx: Auth,
    file: UploadFile = File(...),
    agent_id: UUID | None = Query(
        default=None,
        description=(
            "The agent the file is for. A document is then read the way that agent "
            "reads attachments; without it, the organization's default reader is used, "
            "and the file is read again for an agent that reads differently."
        ),
    ),
    draft: bool = Query(
        default=False,
        description=(
            "Read the document the way the agent's unpublished draft reads it, for "
            "testing the draft. Needs the right to edit the agent."
        ),
    ),
) -> Any:
    """Upload a file to attach to a chat message or an agent run.

    The returned `id` goes in `file_ids`. With an API key, needs `agents:run`.
    A document read by a document parser connection comes back `read_status:
    pending`; poll `GET /files/{id}/info` until it is `ready` or `failed`.
    """
    data = await file.read()
    chat_file = await file_upload_svc.upload_for(
        ctx,
        user_id=current_user.id,
        file_data=data,
        filename=file.filename or "unknown",
        content_type=file.content_type,
        agent_id=agent_id,
        draft=draft,
    )
    return FileUploadResponse.of(chat_file, preview=make_preview(chat_file.parsed_content))


@router.get("/{file_id}", response_model=None)
async def download_file(
    file_id: UUID,
    file_upload_svc: FileUploadSvc,
    current_user: CurrentUser,
    disposition: str = "inline",
) -> Any:
    """Serve a file: the caller's own upload, or an attachment in a chat they may read.

    By default the response is `Content-Disposition: inline` so PDFs, images
    and audio/video render directly inside an `<iframe>` / media tag (used
    by the chat file-preview panel). Pass `?disposition=attachment` to force
    the browser's download dialog (used by the explicit "Download" button).
    """
    try:
        chat_file = await file_upload_svc.get_readable_file(file_id, user_id=current_user.id)
    except NotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="File not found"
        ) from None

    return await chat_file_response(chat_file, disposition=disposition)


@router.get(
    "/{file_id}/info",
    response_model=FileInfo,
    # Public beside the upload: a document a parser connection reads comes back
    # `pending`, and this is where an integration learns it is ready or failed.
    dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))],
)
async def get_file_info(
    file_id: UUID,
    file_upload_svc: FileUploadSvc,
    current_user: CurrentUser,
    ctx: Auth,
) -> Any:
    """Get file metadata, under the same rule as the file itself.

    With an API key, needs `agents:run`, as the upload does, and finds only files of
    the key's own organization.
    """
    try:
        chat_file = await file_upload_svc.get_readable_file(
            file_id,
            user_id=current_user.id,
            key_organization_id=ctx.organization_id if ctx.api_key_id is not None else None,
        )
    except NotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="File not found"
        ) from None

    return FileInfo.of(chat_file, preview=make_preview(chat_file.parsed_content))
