"""Stateless conversions of editor-provided content. Neither route reads a stored app."""

from typing import Any

from fastapi import APIRouter, Depends, Request, Response, UploadFile

from app.api.deps import (
    limit_office_export,
    limit_office_import,
    read_office_export,
    read_office_import,
    require,
)
from app.core.blocking import run_blocking, run_blocking_settled
from app.core.permissions import Perm
from app.schemas.artifact_documents import DocumentMarkdown
from app.services import artifact_documents

router = APIRouter(dependencies=[Depends(require(Perm.ARTIFACTS_VIEW))])


@router.post(
    "/documents/import",
    dependencies=[Depends(limit_office_import)],
    response_model=DocumentMarkdown,
)
async def import_document(file: UploadFile) -> Any:
    """Convert the body text and tables of an uploaded DOCX into editable Markdown."""
    data = await read_office_import(file, artifact_documents.MAX_UPLOAD)
    return await run_blocking(artifact_documents.import_docx, data)


@router.post(
    "/documents/export",
    dependencies=[Depends(limit_office_export, scope="function")],
    response_class=Response,
    response_model=None,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/DocumentMarkdown"}}
            },
        }
    },
)
async def export_document(request: Request) -> Any:
    """Download a DOCX with editable paragraphs and tables. Visuals become captions.

    DOCX and PPTX share six export attempts per member and thirty per organization
    per minute. Each API worker admits one active export per organization.
    """

    document = await read_office_export(request, DocumentMarkdown)
    return Response(
        content=await run_blocking_settled(artifact_documents.export_docx, document.content),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": 'attachment; filename="document.docx"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
