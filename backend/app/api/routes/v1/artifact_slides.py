"""Convert supplied content only. Neither request loads or publishes an existing App."""

from typing import Any

from fastapi import APIRouter, Depends, File, Response, UploadFile

from app.api.deps import limit_office_import, read_office_import, require
from app.core.blocking import run_blocking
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


@router.post("/slides/export", response_model=None, response_class=Response)
async def export_presentation(deck: SlideDeck) -> Any:
    """Download a PowerPoint presentation with editable objects and charts."""

    return Response(
        content=await run_blocking(export_slides, deck),
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={
            "Content-Disposition": 'attachment; filename="presentation.pptx"',
            "Cache-Control": "private, no-store",
        },
    )
