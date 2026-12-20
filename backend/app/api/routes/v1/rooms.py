"""Room routes: conversations people share by membership (#3902).

Creating a room is gated on `rooms:create`. Everything else acts on one room or
on the caller's own list, and `RoomService` decides it by membership: a role
gate cannot see who is in a room, and a viewer put in one must still reach it.

Not part of the public API: a room is people talking, and a key is nobody. What a
room says is read through `GET /conversations/{id}`, which admits its members.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import Auth, RoomSvc, require
from app.core.permissions import Perm
from app.schemas.room import (
    RoomCreate,
    RoomList,
    RoomMemberList,
    RoomMembersAdd,
    RoomRead,
    RoomUpdate,
)

router = APIRouter()


@router.get("", response_model=RoomList)
async def list_rooms(
    service: RoomSvc,
    ctx: Auth,
    include_archived: bool = Query(False, description="Also the archived rooms you are in"),
    joined: bool | None = Query(None, description="True for my rooms, false for rooms I can join"),
    skip: int = Query(0, ge=0, le=2_147_483_647),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """The rooms you are in, and the open rooms you may join, by name."""
    return await service.list_rooms(
        ctx, include_archived=include_archived, joined=joined, skip=skip, limit=limit
    )


@router.post(
    "",
    response_model=RoomRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.ROOMS_CREATE))],
)
async def create_room(data: RoomCreate, service: RoomSvc, ctx: Auth) -> Any:
    """Open a room. You own it; the people named are its first members."""
    return await service.create(ctx, data)


@router.get("/{room_id}", response_model=RoomRead)
async def get_room(room_id: UUID, service: RoomSvc, ctx: Auth) -> Any:
    """One room you are in, or an open one you may join."""
    return await service.get(ctx, room_id)


@router.patch("/{room_id}", response_model=RoomRead)
async def update_room(room_id: UUID, data: RoomUpdate, service: RoomSvc, ctx: Auth) -> Any:
    """Rename, describe, open, close or archive a room you own.

    An administrator outside an open room may archive or restore it.
    An empty room stays archived so nobody inherits its history by joining.
    """
    return await service.update(ctx, room_id, data)


@router.get("/{room_id}/members", response_model=RoomMemberList)
async def list_room_members(room_id: UUID, service: RoomSvc, ctx: Auth) -> Any:
    """Who is in a room you are in, owners first."""
    return await service.members(ctx, room_id)


@router.post("/{room_id}/members", response_model=RoomMemberList)
async def add_room_members(room_id: UUID, data: RoomMembersAdd, service: RoomSvc, ctx: Auth) -> Any:
    """Put colleagues in a room you own."""
    return await service.add_members(ctx, room_id, data)


@router.delete(
    "/{room_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None
)
async def remove_room_member(room_id: UUID, user_id: UUID, service: RoomSvc, ctx: Auth) -> None:
    """Take somebody out of a room you own."""
    await service.remove_member(ctx, room_id, user_id)


@router.post("/{room_id}/join", response_model=RoomRead)
async def join_room(room_id: UUID, service: RoomSvc, ctx: Auth) -> Any:
    """Join an open room."""
    return await service.join(ctx, room_id)


@router.post("/{room_id}/leave", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def leave_room(room_id: UUID, service: RoomSvc, ctx: Auth) -> None:
    """Leave a room. Its owner leaving hands it to whoever joined first."""
    await service.leave(ctx, room_id)
