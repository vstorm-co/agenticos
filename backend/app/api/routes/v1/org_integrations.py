"""Org-level sync source (integration) management.

These endpoints manage sync sources at the organisation level: an integration
without a `collection_name` is a "template" that can later be cloned into one
or more knowledge bases.

Gated on `connections:manage` - the permission the catalog says governs
org-wide credentials - rather than a role-name list. This used to be
`RequireAdminPlus`, the one surface that checked role names, and it refused a
Builder the matrix promised `connections:manage` to.

The gate checks the caller's permission *in their active organization*; it
says nothing about which organization the row in the path belongs to. So the
per-source routes resolve the id through
:meth:`app.services.collection_access.CollectionAccessService.sync_source`
first - otherwise an admin of any organization could trigger, inspect or delete
another one's integration, and these rows hold encrypted credentials.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import (
    Auth,
    CollectionAccessSvc,
    SyncSourceSvc,
    require,
)
from app.core.permissions import Perm
from app.schemas.rag import RAGSyncLogList, RAGSyncResponse
from app.schemas.sync_source import (
    ConnectorList,
    SyncSourceCheck,
    SyncSourceCheckResult,
    SyncSourceCreate,
    SyncSourceList,
    SyncSourceRead,
)

router = APIRouter()


@router.get(
    "",
    response_model=SyncSourceList,
    dependencies=[Depends(require(Perm.CONNECTIONS_MANAGE))],
)
async def list_org_integrations(
    sync_source_svc: SyncSourceSvc,
    ctx: Auth,
) -> Any:
    """List all sync source integrations for the active organisation.

    Returns both unassigned (org-level) and KB-assigned sources.

    This enumerates the *unassigned* ones, which a listing scoped to a
    collection cannot - a source with no `collection_name` belongs to none -
    and is what the "Reusable integrations" section on `/kb` reads. It keeps the assigned rows in the response because they are
    the same organisation's, and a caller wanting the full picture has nowhere
    else to get it; the UI filters to what its own surface owns.
    """
    return await sync_source_svc.list_sources(organization_id=ctx.organization_id)


@router.get(
    "/connectors",
    response_model=ConnectorList,
    dependencies=[Depends(require(Perm.CONNECTIONS_MANAGE))],
)
async def list_org_connectors(
    sync_source_svc: SyncSourceSvc,
) -> Any:
    """List available connector types (Google Drive, S3, …)."""
    return sync_source_svc.list_connectors()


@router.post(
    "/check",
    response_model=SyncSourceCheckResult,
    dependencies=[Depends(require(Perm.CONNECTIONS_MANAGE))],
)
async def check_org_integration(
    data: SyncSourceCheck,
    sync_source_svc: SyncSourceSvc,
    ctx: Auth,
) -> Any:
    """Test an integration's connection before saving it. Stores nothing."""
    return await sync_source_svc.check_connection(data, ctx=ctx)


@router.post(
    "",
    response_model=SyncSourceRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.CONNECTIONS_MANAGE))],
)
async def create_org_integration(
    data: SyncSourceCreate,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Create an org-level integration.

    Omit `collection_name` to keep it unassigned - it can be cloned
    into multiple knowledge bases later.  Pass a `collection_name` to
    immediately wire it to a specific KB collection: the caller must be able
    to write the base its sync writes into, as on every other route that points
    a source at a collection (`CollectionAccessService.source_target`, #2537).
    """
    target = (
        None
        if data.collection_name is None
        else await access.source_target(ctx, data.collection_name)
    )
    return await sync_source_svc.create_source(data, ctx=ctx, knowledge_base=target)


@router.delete(
    "/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    dependencies=[Depends(require(Perm.CONNECTIONS_MANAGE))],
)
async def delete_org_integration(
    source_id: UUID,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> None:
    """Delete an org integration by ID."""
    source = await access.writable_sync_source(ctx, str(source_id))
    await sync_source_svc.delete_source(str(source.id), ctx=ctx)


@router.post(
    "/{source_id}/trigger",
    response_model=RAGSyncResponse,
    dependencies=[Depends(require(Perm.CONNECTIONS_MANAGE))],
)
async def trigger_org_integration(
    source_id: UUID,
    sync_source_svc: SyncSourceSvc,
    access: CollectionAccessSvc,
    ctx: Auth,
) -> Any:
    """Manually trigger a sync run for an org integration."""
    source = await access.writable_sync_source(ctx, str(source_id))
    sync_source_svc.refuse_paused(source)
    sync_log = await sync_source_svc.trigger_sync(str(source.id), user_id=ctx.user_id)
    return RAGSyncResponse(
        id=str(sync_log.id),
        status="running",
        message=f"Sync triggered for integration '{source_id}'",
    )


@router.get(
    "/{source_id}/logs",
    response_model=RAGSyncLogList,
    dependencies=[Depends(require(Perm.CONNECTIONS_MANAGE))],
)
async def list_org_integration_logs(
    source_id: UUID,
    access: CollectionAccessSvc,
    sync_source_svc: SyncSourceSvc,
    ctx: Auth,
    limit: int = Query(20, ge=1, le=100),
) -> Any:
    """List sync run history for a specific org integration."""
    source = await access.sync_source(ctx, str(source_id))
    scope = await access.readable_sync_log_scope(ctx, None)
    return await sync_source_svc.list_logs(source.id, scope=scope, limit=limit)
