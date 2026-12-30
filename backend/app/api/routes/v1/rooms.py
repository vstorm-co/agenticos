"""Room routes: conversations people share by membership (#3902).

Creating a room is gated on `rooms:create`. Everything else acts on one room or
on the caller's own list, and `RoomService` decides it by membership: a role
gate cannot see who is in a room, and a viewer put in one must still reach it.

Not part of the public API: a room is people talking, and a key is nobody. What a
room says is read through `GET /conversations/{id}`, which admits its members.
"""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, UploadFile, status

from app.api.deps import (
    Auth,
    RoomActivitySvc,
    RoomCallSvc,
    RoomScheduleSvc,
    RoomSvc,
    RoomTaskSvc,
    require,
)
from app.core.config import settings
from app.core.permissions import Perm
from app.schemas.file import FileUploadResponse
from app.schemas.room import (
    RoomCreate,
    RoomDirect,
    RoomLink,
    RoomLinkPreview,
    RoomList,
    RoomMemberList,
    RoomMembersAdd,
    RoomMute,
    RoomRead,
    RoomUpdate,
)
from app.schemas.room_activity import (
    RoomActivity,
    RoomCallNotes,
    RoomCallRead,
    RoomCatchUp,
    RoomDecisionCreate,
    RoomMarkKind,
    RoomMarkSet,
    RoomMessagesRemoved,
    RoomPollCreate,
    RoomPollVoteSet,
    RoomScheduledPostCreate,
    RoomScheduledPostRead,
    RoomSearchResults,
    RoomTaskCreate,
    RoomTaskStatusSet,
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


@router.post(
    "/direct",
    response_model=RoomRead,
    dependencies=[Depends(require(Perm.ROOMS_CREATE))],
)
async def open_direct_room(data: RoomDirect, service: RoomSvc, ctx: Auth) -> Any:
    """Your conversation with one colleague, begun if you have none, with a message if you give one."""
    return await service.write_direct(ctx, data)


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


@router.put("/{room_id}/muted", response_model=RoomRead)
async def mute_room(room_id: UUID, data: RoomMute, service: RoomSvc, ctx: Auth) -> Any:
    """Choose whether your phone and browser tell you what is written in the room."""
    return await service.mute(ctx, room_id, muted=data.muted)


@router.post("/{room_id}/leave", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def leave_room(room_id: UUID, service: RoomSvc, ctx: Auth) -> None:
    """Leave a room. Its owner leaving hands it to whoever joined first."""
    await service.leave(ctx, room_id)


@router.post(
    "/{room_id}/files", response_model=FileUploadResponse, status_code=status.HTTP_201_CREATED
)
async def upload_room_file(room_id: UUID, file: UploadFile, service: RoomSvc, ctx: Auth) -> Any:
    """Stage an attachment for the sender. Others can read it only after the post commits."""
    data = await file.read(settings.CHAT_MAX_UPLOAD_SIZE_MB * 1024 * 1024 + 1)
    return await service.upload_file(ctx, room_id, file.filename or "", file.content_type, data)


@router.delete("/{room_id}/messages/{message_id}", response_model=RoomMessagesRemoved)
async def remove_room_message(
    room_id: UUID, message_id: UUID, service: RoomSvc, ctx: Auth, everyone: bool = False
) -> Any:
    """Hide a message for yourself. Only its author or a room owner may withdraw it for everyone."""
    removed = await service.remove_message(ctx, room_id, message_id, everyone=everyone)
    return RoomMessagesRemoved(message_ids=removed)


@router.post("/{room_id}/link-preview", response_model=RoomLinkPreview)
async def preview_room_link(room_id: UUID, data: RoomLink, service: RoomSvc, ctx: Auth) -> Any:
    """Read title and description from a public HTTPS page on explicit request."""
    return await service.preview_link(ctx, room_id, data.url)


@router.get("/{room_id}/activity", response_model=RoomActivity)
async def read_room_activity(room_id: UUID, service: RoomActivitySvc, ctx: Auth) -> Any:
    """What the room keeps beside its messages: pins, decisions, polls, tasks and a call.

    Scheduled messages in it are your own; nobody else sees that they wait.
    """
    return await service.read(ctx, room_id)


@router.get("/{room_id}/search", response_model=RoomSearchResults)
async def search_room(
    room_id: UUID,
    service: RoomActivitySvc,
    ctx: Auth,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    skip: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> Any:
    """Messages and files in the room that hold every word asked for, newest first."""
    return await service.search(ctx, room_id, q, skip=skip)


@router.get("/{room_id}/catch-up", response_model=RoomCatchUp)
async def catch_up_with_room(
    room_id: UUID, service: RoomActivitySvc, ctx: Auth, since: datetime
) -> Any:
    """What you missed since `since`: decisions, messages naming you, files, open polls."""
    return await service.catch_up(ctx, room_id, since)


@router.put("/{room_id}/messages/{message_id}/marks/{kind}", response_model=RoomActivity)
async def mark_room_message(
    room_id: UUID,
    message_id: UUID,
    kind: RoomMarkKind,
    data: RoomMarkSet,
    service: RoomActivitySvc,
    ctx: Auth,
) -> Any:
    """Pin a message, or keep it as a decision."""
    return await service.mark(ctx, room_id, message_id, kind, data)


@router.delete("/{room_id}/messages/{message_id}/marks/{kind}", response_model=RoomActivity)
async def unmark_room_message(
    room_id: UUID, message_id: UUID, kind: RoomMarkKind, service: RoomActivitySvc, ctx: Auth
) -> Any:
    """Take a pin or a decision back. The message stays."""
    return await service.unmark(ctx, room_id, message_id, kind)


@router.post(
    "/{room_id}/decisions", response_model=RoomActivity, status_code=status.HTTP_201_CREATED
)
async def add_room_decision(
    room_id: UUID, data: RoomDecisionCreate, service: RoomActivitySvc, ctx: Auth
) -> Any:
    """Post what was agreed as your message, and keep it as a decision."""
    return await service.decide(ctx, room_id, data)


@router.post("/{room_id}/polls", response_model=RoomActivity, status_code=status.HTTP_201_CREATED)
async def start_room_poll(
    room_id: UUID, data: RoomPollCreate, service: RoomActivitySvc, ctx: Auth
) -> Any:
    """Ask the room to vote. The question is posted as your message."""
    return await service.start_poll(ctx, room_id, data)


@router.put("/{room_id}/polls/{message_id}/vote", response_model=RoomActivity)
async def vote_in_room_poll(
    room_id: UUID, message_id: UUID, data: RoomPollVoteSet, service: RoomActivitySvc, ctx: Auth
) -> Any:
    """Set your vote, in place of the one before. An empty list takes it back."""
    return await service.vote(ctx, room_id, message_id, data.choices)


@router.post("/{room_id}/polls/{message_id}/close", response_model=RoomActivity)
async def close_room_poll(
    room_id: UUID, message_id: UUID, service: RoomActivitySvc, ctx: Auth
) -> Any:
    """End a poll you asked, or any poll in a room you own."""
    return await service.close_poll(ctx, room_id, message_id)


@router.post(
    "/{room_id}/messages/{message_id}/task",
    response_model=RoomActivity,
    status_code=status.HTTP_201_CREATED,
)
async def make_room_task(
    room_id: UUID, message_id: UUID, data: RoomTaskCreate, service: RoomTaskSvc, ctx: Auth
) -> Any:
    """Make a message a task of one person in the room, or of an agent working for you."""
    return await service.create(ctx, room_id, message_id, data)


@router.post("/{room_id}/tasks", response_model=RoomActivity, status_code=status.HTTP_201_CREATED)
async def add_room_task(
    room_id: UUID, data: RoomTaskCreate, service: RoomTaskSvc, ctx: Auth
) -> Any:
    """Give a new task to one person in the room or to an agent. Its title is posted as your message."""
    return await service.start(ctx, room_id, data)


@router.put("/{room_id}/tasks/{task_id}/status", response_model=RoomActivity)
async def set_room_task_status(
    room_id: UUID, task_id: UUID, data: RoomTaskStatusSet, service: RoomTaskSvc, ctx: Auth
) -> Any:
    """Say where a task made from this room's message stands."""
    return await service.set_status(ctx, room_id, task_id, data.status)


@router.post(
    "/{room_id}/scheduled",
    response_model=list[RoomScheduledPostRead],
    status_code=status.HTTP_201_CREATED,
)
async def schedule_room_message(
    room_id: UUID, data: RoomScheduledPostCreate, service: RoomScheduleSvc, ctx: Auth
) -> Any:
    """Write a message now and have it sent later. Answers with all you have waiting here."""
    return await service.schedule(ctx, room_id, data)


@router.delete("/{room_id}/scheduled/{post_id}", response_model=list[RoomScheduledPostRead])
async def cancel_room_message(
    room_id: UUID, post_id: UUID, service: RoomScheduleSvc, ctx: Auth
) -> Any:
    """Take a waiting message of yours back."""
    return await service.cancel(ctx, room_id, post_id)


@router.put("/{room_id}/call/notes", response_model=RoomCallRead)
async def write_room_call_notes(
    room_id: UUID, data: RoomCallNotes, service: RoomCallSvc, ctx: Auth
) -> Any:
    """Write down what the call agrees. It stays in the room as a decision afterwards."""
    return await service.take_notes(
        ctx, room_id, data.notes, written_over=data.written_over, call_id=data.call_id
    )
