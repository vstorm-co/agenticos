"""Reports of objectionable messages, decided by the people who manage members."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import Auth, ContentReportSvc, require
from app.core.permissions import Perm
from app.db.models.content_report import ReportStatus
from app.schemas.content_report import ContentReportList, ContentReportRead

router = APIRouter()


@router.get(
    "",
    response_model=ContentReportList,
    dependencies=[Depends(require(Perm.MEMBERS_MANAGE))],
)
async def list_content_reports(
    ctx: Auth,
    service: ContentReportSvc,
    status: ReportStatus = Query(ReportStatus.OPEN, description="Which reports to list"),
    skip: int = Query(0, ge=0, description="Items to skip"),
    limit: int = Query(50, ge=1, le=100, description="Max items to return"),
) -> Any:
    """The organization's reports in one status, the newest first."""
    items, total = await service.list_reports(ctx, status, skip, limit)
    return ContentReportList(items=items, total=total)


@router.post(
    "/{report_id}/dismiss",
    response_model=ContentReportRead,
    dependencies=[Depends(require(Perm.MEMBERS_MANAGE))],
)
async def dismiss_content_report(report_id: UUID, ctx: Auth, service: ContentReportSvc) -> Any:
    """Close the report and leave the message as it is."""
    return await service.dismiss(ctx, report_id)


@router.post(
    "/{report_id}/remove-content",
    response_model=ContentReportRead,
    dependencies=[Depends(require(Perm.MEMBERS_MANAGE))],
)
async def remove_reported_content(report_id: UUID, ctx: Auth, service: ContentReportSvc) -> Any:
    """Delete the reported message for everyone, and close every open report of it."""
    return await service.remove_content(ctx, report_id)
