"""One sharing API, generated per resource type.

Agents, collections and skills share the same sharing model - an owner, a
visibility, and a list of explicit grants to members or groups - because the access rules underneath
them are deliberately resource-type agnostic. Writing the same four endpoints
three times would guarantee they drift: the fix applied to one, the field added
to another.

So the routes are built once and stamped out per type. What varies is only which
table a row is loaded from, which is the single argument this factory takes.

There *are* three routers, not one: `sharing.py` builds and names them, and each
is mounted under its own prefix with its own OpenAPI tags, so a client reading
the schema sees `/agents/{id}/sharing` and `/skills/{id}/sharing` as the
separate endpoints they are. What is shared is the definition, not the router.
Writing them out three times would buy nothing but three places to fix the next
bug in.

Nothing here builds a response body. Turning rows into `ResourceSharing` is
`ResourceSharing.of` - a route module that also owns serialization is how the
fourth resource type ends up with a subtly different payload.
"""

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from fastapi import APIRouter, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Auth, DBSession, SharingSvc
from app.api.public_api import ASSISTANT
from app.core.permissions import AuthContext
from app.db.models.resource_grant import GrantLevel, Visibility
from app.schemas.resource_grant import (
    OwnerTransfer,
    OwnerTransferRead,
    ResourceGrantRead,
    ResourceGrantUpsert,
    ResourceSharing,
    SharingDeferred,
    VisibilityUpdate,
)
from app.services.access import ResourceType
from app.services.sharing import Deferred, SharingService

_REQUESTED = (
    "For resource types whose guard defers widening: a request was filed instead of sharing, "
    "and nothing is applied until it is decided"
)


def _requested(deferred: Deferred) -> JSONResponse:
    body = SharingDeferred(request_id=deferred.request_id, waiting_for=deferred.waiting_for)
    return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=jsonable_encoder(body))


# Loads one row of this resource type inside the caller's organization, or raises 404.
ResourceLoader = Callable[[AsyncSession, UUID, AuthContext], Awaitable[Any]]


def build_sharing_router(
    *,
    resource_type: ResourceType,
    load: ResourceLoader,
    platform_tools: bool = False,
    transferable: bool = False,
) -> APIRouter:
    """Five sharing endpoints for one resource type.

    The path parameter is `resource_id` for every type rather than `agent_id`,
    `kb_id` and so on: FastAPI binds path parameters by name, so per-type names
    would mean a separate handler per type - four near-identical functions for a
    cosmetic difference in the generated schema.

    Args:
        resource_type: Which permissions govern it, and the key stored on grants.
        load: How to fetch one row of it for the caller, inside their organization.
        platform_tools: Whether the platform's own tools may call these routes, so an
            agent operating the platform can share as its person could. Never for a
            type that holds a credential.
    """
    router = APIRouter(dependencies=[ASSISTANT] if platform_tools else [])

    async def _resolve(db: AsyncSession, resource_id: UUID, ctx: AuthContext) -> Any:
        return await load(db, resource_id, ctx)

    async def _sharing_of(service: SharingService, ctx: Any, resource: Any) -> ResourceSharing:
        state = await service.get_sharing(ctx, resource, resource_type=resource_type)
        return ResourceSharing.of(
            resource,
            resource_type=resource_type.key,
            grants=state.grants,
            emails=state.emails,
            group_names=state.group_names,
            may_change_owner=service.may_change_owner(ctx, resource, resource_type=resource_type),
        )

    @router.get("/{resource_id}/sharing", response_model=ResourceSharing)
    async def get_sharing(
        resource_id: UUID,
        db: DBSession,
        service: SharingSvc,
        ctx: Auth,
    ) -> Any:
        """Owner, visibility, and who this is shared with."""
        return await _sharing_of(service, ctx, await _resolve(db, resource_id, ctx))

    @router.put(
        "/{resource_id}/sharing/grants",
        response_model=ResourceGrantRead,
        responses={202: {"model": SharingDeferred, "description": _REQUESTED}},
    )
    async def share(
        resource_id: UUID,
        data: ResourceGrantUpsert,
        db: DBSession,
        service: SharingSvc,
        ctx: Auth,
    ) -> Any:
        """Share with a member or a group, or change the level they already have.

        Answers 202 with the request filed, and applies nothing, for a resource type whose
        guard defers widening to someone else (a page that reads live data, when the
        caller may edit it but is not the one who decides who sees its data).
        """
        resource = await _resolve(db, resource_id, ctx)
        if data.subject_group_id is not None:
            grant = await service.share_with_group(
                ctx,
                resource,
                resource_type=resource_type,
                group_id=data.subject_group_id,
                level=GrantLevel(data.level),
                confirmed=data.confirmed,
                discussion=data.discussion,
            )
        else:
            # `ResourceGrantUpsert` guarantees exactly one subject, so with no
            # group named there is a person.
            assert data.subject_user_id is not None
            grant = await service.share(
                ctx,
                resource,
                resource_type=resource_type,
                subject_user_id=data.subject_user_id,
                level=GrantLevel(data.level),
                confirmed=data.confirmed,
                discussion=data.discussion,
            )
        if isinstance(grant, Deferred):
            return _requested(grant)
        return ResourceGrantRead.of(grant, emails={}, group_names={})

    @router.delete(
        "/{resource_id}/sharing/grants/{subject_user_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        response_model=None,
    )
    async def unshare(
        resource_id: UUID,
        subject_user_id: UUID,
        db: DBSession,
        service: SharingSvc,
        ctx: Auth,
    ) -> None:
        """Stop sharing with a member."""
        resource = await _resolve(db, resource_id, ctx)
        await service.revoke(
            ctx, resource, resource_type=resource_type, subject_user_id=subject_user_id
        )

    @router.delete(
        "/{resource_id}/sharing/group-grants/{group_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        response_model=None,
    )
    async def unshare_group(
        resource_id: UUID,
        group_id: UUID,
        db: DBSession,
        service: SharingSvc,
        ctx: Auth,
    ) -> None:
        """Stop sharing with a group."""
        resource = await _resolve(db, resource_id, ctx)
        await service.revoke_group(ctx, resource, resource_type=resource_type, group_id=group_id)

    @router.patch(
        "/{resource_id}/sharing/visibility",
        response_model=ResourceSharing,
        responses={202: {"model": SharingDeferred, "description": _REQUESTED}},
    )
    async def set_visibility(
        resource_id: UUID,
        data: VisibilityUpdate,
        db: DBSession,
        service: SharingSvc,
        ctx: Auth,
    ) -> Any:
        """Make it private, team-visible or org-visible.

        Widening a resource whose guard defers it answers 202, as for a grant.
        """
        resource = await _resolve(db, resource_id, ctx)
        changed = await service.set_visibility(
            ctx, resource, resource_type=resource_type, visibility=Visibility(data.visibility)
        )
        if isinstance(changed, Deferred):
            return _requested(changed)
        return await _sharing_of(service, ctx, resource)

    if transferable:

        @router.put("/{resource_id}/owner", response_model=OwnerTransferRead)
        async def transfer_owner(
            resource_id: UUID,
            data: OwnerTransfer,
            db: DBSession,
            service: SharingSvc,
            ctx: Auth,
        ) -> Any:
            """Hand it to another active member of the organization.

            Its owner may, or an Owner or Admin for any row - never a grant to edit it, and
            never while impersonating. The new owner's role must be able to edit this kind of
            thing. Their own grant on it is removed; the previous owner keeps an edit grant
            when `keep_previous_owner` is set. Audited `resource.owner_changed`.

            Answers with what changed rather than the sharing state: an owner who gave a
            private row away keeping nothing can no longer read it.
            """
            resource = await _resolve(db, resource_id, ctx)
            change = await service.transfer_owner(
                ctx,
                resource,
                resource_type=resource_type,
                to_user_id=data.user_id,
                keep_previous_owner=data.keep_previous_owner,
            )
            return OwnerTransferRead(
                resource_type=resource_type.key,
                resource_id=resource.id,
                owner_user_id=change.new_owner_id,
                previous_owner_user_id=change.previous_owner_id,
                kept_previous_owner=change.kept_previous_owner,
            )

    return router
