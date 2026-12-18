"""Reusable source configuration, delivery history, and live capture."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import Auth, EventSourceSampleSvc, EventSourceSvc, limit_workflow_webhook, require
from app.api.public_api import PUBLIC
from app.core.permissions import Perm
from app.schemas.event_source import (
    EventSourceCreate,
    EventSourceCreated,
    EventSourceList,
    EventSourceRead,
    EventSourceUpdate,
    RecentSourceDeliveries,
    SourceCapture,
    SourceCredentials,
    SourceDeliveryDetail,
    SourceListening,
    SourceUsageList,
)
from app.services.event_sources import source_acknowledgement
from app.services.workflow_execution.resume import read_workflow_body

router = APIRouter(dependencies=[PUBLIC])
public_router = APIRouter()


@router.get(
    "", response_model=EventSourceList, dependencies=[Depends(require(Perm.EVENT_SOURCES_VIEW))]
)
async def list_sources(
    ctx: Auth,
    service: EventSourceSvc,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """List a page of sources visible to the caller."""
    return await service.list(ctx, skip=skip, limit=limit)


@router.post(
    "",
    response_model=EventSourceCreated,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.EVENT_SOURCES_CREATE))],
)
async def create_source(data: EventSourceCreate, ctx: Auth, service: EventSourceSvc) -> Any:
    return await service.create(ctx, data)


@router.get("/{source_id}", response_model=EventSourceRead)
async def read_source(source_id: UUID, ctx: Auth, service: EventSourceSvc) -> Any:
    return await service.read(ctx, await service.get(ctx, source_id))


@router.patch("/{source_id}", response_model=EventSourceRead)
async def update_source(
    source_id: UUID, data: EventSourceUpdate, ctx: Auth, service: EventSourceSvc
) -> Any:
    return await service.update(ctx, source_id, data)


@router.delete("/{source_id}", response_model=None, status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(source_id: UUID, ctx: Auth, service: EventSourceSvc) -> Any:
    await service.delete(ctx, source_id)


@router.post(
    "/{source_id}/credentials", response_model=None, status_code=status.HTTP_204_NO_CONTENT
)
async def replace_credentials(
    source_id: UUID, data: SourceCredentials, ctx: Auth, service: EventSourceSvc
) -> Any:
    await service.replace_credentials(ctx, source_id, data)


@router.get("/{source_id}/usage", response_model=SourceUsageList)
async def source_usage(source_id: UUID, ctx: Auth, service: EventSourceSvc) -> Any:
    return await service.usage(ctx, source_id)


@router.get("/{source_id}/deliveries", response_model=RecentSourceDeliveries)
async def source_deliveries(source_id: UUID, ctx: Auth, service: EventSourceSvc) -> Any:
    """List the 20 newest accepted receipts with dispatch counts, without payloads or headers.

    Admitted means handed off to a target, not that its run completed successfully.
    """
    return await service.recent_deliveries(ctx, source_id)


@router.get("/{source_id}/deliveries/{delivery_id}", response_model=SourceDeliveryDetail)
async def source_delivery_detail(
    source_id: UUID, delivery_id: UUID, ctx: Auth, service: EventSourceSvc, response: Response
) -> Any:
    """Inspect a retained authenticated request, its HTTP acknowledgement and dispatch outcomes.

    Requires permission to use the source. Authentication headers are not exposed.
    """
    response.headers["Cache-Control"] = "no-store"
    return await service.delivery_detail(ctx, source_id, delivery_id)


@router.post("/{source_id}/listen", response_model=SourceListening)
async def listen(source_id: UUID, ctx: Auth, service: EventSourceSampleSvc) -> Any:
    """Listen for the next delivery using this source's use permission; no target is required."""
    return await service.listen(ctx, source_id)


@router.get("/{source_id}/listen/{token}", response_model=SourceCapture)
async def caught(source_id: UUID, token: str, ctx: Auth, service: EventSourceSampleSvc) -> Any:
    """Read your listener's sample while you can still use the source in this organization."""
    return await service.caught(ctx, source_id, token)


@public_router.post(
    "/{source_id:uuid}",
    dependencies=[Depends(limit_workflow_webhook)],
    response_model=None,
    status_code=status.HTTP_202_ACCEPTED,
    responses={status.HTTP_200_OK: {"description": "Linear delivery accepted"}},
)
async def receive(
    source_id: UUID, request: Request, service: EventSourceSvc, samples: EventSourceSampleSvc
) -> Any:
    """Receive an authenticated JSON delivery at the Event Source's one public URL.

    The UUID identifies the source, not a provider, workflow, or routine trigger.
    If configured, a signature is verified against the raw body. The delivery is
    acknowledged after durable receipt and queueing for active subscribers,
    without waiting for their runs. Retries with the same delivery ID do not
    dispatch again. Linear receives HTTP 200; other providers receive HTTP 202.
    """
    body = await read_workflow_body(request.stream())
    received_at = datetime.now(UTC)
    source, receipt, _ = await service.receive(source_id, body=body, headers=request.headers)
    assert receipt.body is not None
    samples.capture_after_commit(
        source.id,
        body=receipt.body,
        delivery_id=receipt.external_id or str(receipt.id),
        received_at=received_at,
    )
    acknowledgement = source_acknowledgement(source.provider)
    return Response(status_code=acknowledgement.status_code, headers=acknowledgement.headers)
