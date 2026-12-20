"""Convert supplied content only. Neither request loads or publishes an existing App."""

from typing import Any

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile

from app.api.deps import (
    limit_office_export,
    limit_office_import,
    read_office_export,
    read_office_import,
    require,
)
from app.core.blocking import run_blocking, run_blocking_settled
from app.core.config import settings
from app.core.permissions import Perm
from app.schemas.artifact_slides import SlideDeck, SlideImport
from app.services.artifact_slides import export_slides, import_slides

router = APIRouter(dependencies=[Depends(require(Perm.ARTIFACTS_VIEW))])


@router.post(
    "/slides/import", dependencies=[Depends(limit_office_import)], response_model=SlideImport
)
async def import_presentation(file: UploadFile = File(...)) -> Any:
    """Import PPTX objects into the slide editor, reporting skipped shapes."""

    content = await read_office_import(file, settings.ARTIFACT_MAX_BYTES)
    return await run_blocking(import_slides, content)


@router.post(
    "/slides/export",
    dependencies=[Depends(limit_office_export, scope="function")],
    response_class=Response,
    response_model=None,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/SlideDeck"}}},
        }
    },
)
async def export_presentation(request: Request) -> Any:
    """Download a PowerPoint presentation with editable objects and charts.

    DOCX and PPTX share six export attempts per member and thirty per organization
    per minute. Each API worker admits one active export per organization.
    """

    deck = await read_office_export(request, SlideDeck)
    return Response(
        content=await run_blocking_settled(export_slides, deck),
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={
            "Content-Disposition": 'attachment; filename="presentation.pptx"',
            "Cache-Control": "private, no-store",
        },
    )
