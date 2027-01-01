"""What the signed-in person watches in their own connections (#2301).

Under `/me`, like suggestions: a watch reads one person's own account, what it
finds is theirs alone, and only they change it. The one view of anybody else's is
`GET /watches` on `org_router`: whose it is, which agent runs it and how often it
looks, for a reader of the organization's run history.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import Auth, WatchSvc, key_needs, require
from app.api.public_api import PUBLIC
from app.core.permissions import Perm
from app.schemas.watch import (
    OthersWatchList,
    WatchConnectionRead,
    WatchCreate,
    WatchList,
    WatchPresetList,
    WatchPresetRead,
    WatchRead,
    WatchUpdate,
)

router = APIRouter(dependencies=[PUBLIC, Depends(key_needs(Perm.AGENTS_RUN))])

org_router = APIRouter()


@org_router.get(
    "/watches",
    response_model=OthersWatchList,
    dependencies=[Depends(require(Perm.RUNS_VIEW))],
)
async def list_watches_of_others(
    service: WatchSvc,
    ctx: Auth,
    skip: int = Query(0, ge=0, description="Items to skip"),
    limit: int = Query(50, ge=1, le=100, description="Max items to return"),
) -> Any:
    """Everybody else's watches in the organization; the caller's own are `GET /me/watches`."""
    items, total = await service.list_of_others(ctx, skip=skip, limit=limit)
    return OthersWatchList(items=items, total=total)


@router.get("/connections", response_model=list[WatchConnectionRead])
async def watch_connections(service: WatchSvc, ctx: Auth) -> Any:
    """Personal MCP servers and native accounts the caller may watch."""
    return await service.connections(ctx)


@router.get("", response_model=WatchList)
async def list_my_watches(service: WatchSvc, ctx: Auth) -> Any:
    """The person's watches here, and why any that is on is not being read."""
    items = await service.list_mine(ctx)
    return WatchList(items=items, total=len(items))


@router.get("/presets", response_model=WatchPresetList)
async def list_watch_presets(service: WatchSvc, ctx: Auth) -> Any:
    """Ready-made watches, by the catalog server each is for."""
    items = [
        WatchPresetRead(
            key=preset.key,
            server=preset.catalog_key,
            instructions=preset.instructions,
            interval_minutes=preset.interval_minutes,
            urgent=preset.urgent,
        )
        for preset in service.presets()
    ]
    return WatchPresetList(items=items, total=len(items))


@router.post("", response_model=WatchRead, status_code=status.HTTP_201_CREATED)
async def create_watch(data: WatchCreate, service: WatchSvc, ctx: Auth) -> Any:
    """Watch one of the person's own connections; the first look is within a minute."""
    return await service.create(ctx, data)


@router.patch("/{watch_id}", response_model=WatchRead)
async def update_watch(watch_id: UUID, data: WatchUpdate, service: WatchSvc, ctx: Auth) -> Any:
    """Change what it looks for, how often, what to leave out, or switch it off."""
    return await service.update(ctx, watch_id, data)


@router.delete("/{watch_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_watch(watch_id: UUID, service: WatchSvc, ctx: Auth) -> None:
    """Stop watching, and drop what it found."""
    await service.delete(ctx, watch_id)
