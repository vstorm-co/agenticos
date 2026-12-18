"""Live previews of web apps an agent runs in a conversation's sandbox (#3184)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response, status

from app.api.deps import Auth, CurrentSessionId, SandboxPreviewSvc
from app.api.public_api import INTERNAL
from app.schemas.sandbox_preview import SandboxPreviewEntry, SandboxPreviewList

router = APIRouter()


@router.get(
    "/conversations/{conversation_id}/sandbox-previews",
    response_model=SandboxPreviewList,
    openapi_extra=INTERNAL,
)
async def list_sandbox_previews(
    conversation_id: UUID, service: SandboxPreviewSvc, ctx: Auth
) -> Any:
    """The conversation's previews, newest first, for anyone who may take a turn in it."""
    return await service.list(ctx, conversation_id)


@router.get(
    "/conversations/{conversation_id}/sandbox-previews/{preview_id}/entry",
    response_model=SandboxPreviewEntry,
    openapi_extra=INTERNAL,
)
async def enter_sandbox_preview(
    conversation_id: UUID,
    preview_id: UUID,
    request: Request,
    service: SandboxPreviewSvc,
    ctx: Auth,
    session_id: CurrentSessionId,
) -> Any:
    """A one-minute address that opens the preview on its own host.

    The preview host has no console cookie, so this address carries the sign-in:
    signing out, leaving the organization or losing the conversation ends the
    preview's access too. Answers 409 with the reason when the app is not running.
    """
    return await service.entry(
        ctx,
        conversation_id,
        preview_id,
        session_id=session_id,
        mfa_verified=getattr(request.state, "mfa_verified", False),
    )


@router.delete(
    "/conversations/{conversation_id}/sandbox-previews/{preview_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    openapi_extra=INTERNAL,
)
async def close_sandbox_preview(
    conversation_id: UUID, preview_id: UUID, service: SandboxPreviewSvc, ctx: Auth
) -> Any:
    """Close the preview here and in the sandbox. The server itself keeps running."""
    await service.close(ctx, conversation_id, preview_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
