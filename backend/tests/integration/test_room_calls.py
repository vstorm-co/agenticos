"""Voice calls in a room, against real rows (#3902).

Redis is an in-memory stand-in for who is in the call. What is proved is who may
join, that two people at once share one call, and what the room keeps afterwards.
"""

import json
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.redis import RedisClient
from app.core.config import settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ExternalServiceError,
    NotFoundError,
)
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.room_activity import RoomCall, RoomMark
from app.schemas.room_activity import CALL_NOTES_MAX, RoomMarkSet
from app.services import chat_room
from app.services import room_call as room_call_module
from app.services.conversation import ConversationService
from app.services.room import RoomService
from app.services.room_activity import RoomActivityService
from app.services.room_call import PEOPLE_MAX, RoomCallService
from app.worker.tasks import room_tasks
from tests.integration.room_world import RoomWorld, room_world
from tests.test_chat_room import _Store

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def store() -> Iterator[_Store]:
    store = _Store()
    client = MagicMock(spec=RedisClient)
    client.raw = store
    client.hash_all = store.hash_all
    chat_room.configure(client)
    yield store
    chat_room.configure(None)


async def _live(db: AsyncSession, room: uuid.UUID) -> uuid.UUID:
    """The call going on, or an id nothing has."""
    going = select(RoomCall.id).where(RoomCall.conversation_id == room, RoomCall.ended_at.is_(None))
    return await db.scalar(going) or uuid.uuid4()


async def _said(db: AsyncSession, world: RoomWorld) -> list[str]:
    return list(
        await db.scalars(select(Message.content).where(Message.conversation_id == world.room.id))
    )


async def test_a_call_leaves_its_notes_in_the_room_as_a_decision(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room, org = world.room.id, world.organization.id
    assert await service.join(world.ctx("ada"), room, "tab-a") == {}
    assert await service.join(world.ctx("grace"), room, "tab-g") == {"tab-a": world.id("ada")}
    # A reload comes back into the same call.
    assert await service.join(world.ctx("grace"), room, "tab-g") == {"tab-a": world.id("ada")}
    live = await service.live(room)
    assert live is not None and [one.name for one in live.people] == ["Ada", "Grace"]

    noted = await service.take_notes(
        world.ctx("grace"), room, " Ship\non Friday ", call_id=await _live(db, room)
    )
    assert noted.notes == "Ship\non Friday"
    assert await _said(db, world) == ["📞 Ada"]
    open_room = await RoomActivityService(db).read(world.ctx("ada"), room)
    assert open_room.call is not None and open_room.call.notes == "Ship\non Friday"
    [held] = open_room.calls
    assert held.minutes is None and [one.name for one in held.people] == ["Ada", "Grace"]
    listed = {one.id: one for one in (await RoomService(db).list_rooms(world.ctx("grace"))).items}
    assert (listed[room].call_count, listed[room].unread_count) == (2, 1)

    await service.leave(org, room, "tab-a")
    await service.leave(org, room, "tab-g")
    assert await _said(db, world) == ["📞 1 min · Ada, Grace\n\nShip\non Friday"]
    activity = await RoomActivityService(db).read(world.ctx("ada"), room)
    assert activity.call is None
    assert [(one.minutes, one.notes) for one in activity.calls] == [(1, "Ship\non Friday")]
    assert [one.text for one in activity.decisions] == ["Ship on Friday"]
    await service.leave(org, room, "tab-g")
    assert len(await _said(db, world)) == 1


async def test_a_call_is_its_rooms_members_alone(db: AsyncSession, store: _Store) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room = world.room.id
    with pytest.raises(NotFoundError):
        await service.join(world.ctx("eve"), room, "tab-e")
    with pytest.raises(NotFoundError, match="No call"):
        await service.take_notes(world.ctx("ada"), room, "x", call_id=await _live(db, room))
    await service.join(world.ctx("ada"), room, "tab-a")
    with pytest.raises(AuthorizationError):
        await service.take_notes(world.ctx("grace"), room, "x", call_id=await _live(db, room))


async def test_somebody_who_waited_alone_is_still_seen_to_have_called(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    await service.join(world.ctx("ada"), world.room.id, "tab-a")
    await service.leave(world.organization.id, world.room.id, "tab-a")
    assert await _said(db, world) == ["📞 1 min · Ada"]


async def test_a_call_everybody_dropped_out_of_is_closed_by_the_next(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room = world.room.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.join(world.ctx("grace"), room, "tab-g")
    store.hashes.clear()
    assert await service.live(room) is None
    await service.join(world.ctx("ada"), room, "tab-b")
    assert sorted(await _said(db, world)) == ["📞 Ada", "📞 Ada, Grace"]
    over = (await RoomActivityService(db).read(world.ctx("grace"), room)).calls[1]
    assert over.minutes is None
    assert await db.scalar(select(func.count()).select_from(RoomCall)) == 2


async def test_the_sweep_ends_a_call_nobody_is_left_in(
    db: AsyncSession, store: _Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room = world.room.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.take_notes(world.ctx("ada"), room, "Ship", call_id=await _live(db, room))

    @asynccontextmanager
    async def shared() -> AsyncIterator[AsyncSession]:
        yield db

    monkeypatch.setattr(room_tasks, "get_worker_db_context", shared)
    assert await room_tasks.end_abandoned_calls() == 0
    store.hashes.clear()
    client = chat_room._redis
    # Redis away says nothing of who still talks.
    chat_room.configure(None)
    assert await room_tasks.end_abandoned_calls() == 0
    chat_room.configure(client)
    with monkeypatch.context() as raced:
        # Ended by the last to leave while the sweep waited for the room.
        raced.setattr(room_call_module.room_call_repo, "live", AsyncMock(return_value=None))
        assert await room_tasks.end_abandoned_calls() == 0
    call = await room_call_module.room_call_repo.live(db, room)
    assert call is not None and call.message_id is not None
    # What somebody already wrote down as agreed is not written over by the notes.
    await RoomActivityService(db).mark(
        world.ctx("ada"), room, call.message_id, "decision", RoomMarkSet(text="On Friday")
    )
    assert await room_tasks.end_abandoned_calls() == 1
    activity = await RoomActivityService(db).read(world.ctx("ada"), room)
    assert [one.text for one in activity.decisions] == ["On Friday"]


async def test_notes_saved_late_never_land_in_the_next_call(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room = world.room.id
    await service.join(world.ctx("ada"), room, "tab-a")
    first = await service.live(room)
    assert first is not None
    await service.leave(world.organization.id, room, "tab-a")
    await service.join(world.ctx("ada"), room, "tab-b")
    with pytest.raises(NotFoundError):
        await service.take_notes(world.ctx("ada"), room, "About the first", call_id=first.id)


async def test_two_people_writing_the_notes_at_once_lose_nothing(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room = world.room.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.join(world.ctx("grace"), room, "tab-g")
    await service.take_notes(
        world.ctx("ada"), room, "Agenda", written_over="", call_id=await _live(db, room)
    )
    await service.take_notes(
        world.ctx("ada"), room, "Agenda\nShip", written_over="Agenda", call_id=await _live(db, room)
    )
    both = await service.take_notes(
        world.ctx("grace"),
        room,
        "Agenda\nTest",
        written_over="Agenda",
        call_id=await _live(db, room),
    )
    assert both.notes == "Agenda\nShip\nTest"
    with pytest.raises(BadRequestError, match="full"):
        await service.take_notes(
            world.ctx("ada"),
            room,
            "x" * CALL_NOTES_MAX,
            written_over="Agenda",
            call_id=await _live(db, room),
        )


async def test_a_full_call_and_a_missing_redis_are_refused(db: AsyncSession, store: _Store) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room = world.room.id
    for number in range(PEOPLE_MAX):
        await chat_room.call_join(str(room), uuid.uuid4(), f"tab-{number}")
    assert await service.live(room) is None
    with pytest.raises(BadRequestError, match="full"):
        await service.join(world.ctx("ada"), room, "tab-a")
    # Redis goes between the roster being read and the browser being added to it.
    with (
        patch.object(chat_room, "call_peers", AsyncMock(return_value={})),
        patch.object(chat_room, "call_join", AsyncMock(return_value=False)),
        pytest.raises(ExternalServiceError),
    ):
        await service.join(world.ctx("ada"), room, "tab-a")
    chat_room.configure(None)
    with pytest.raises(ExternalServiceError):
        await service.join(world.ctx("ada"), room, "tab-a")


async def test_a_call_ends_in_a_room_archived_meanwhile_without_its_starter(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room, org = world.room.id, world.organization.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.join(world.ctx("grace"), room, "tab-g")
    await service.take_notes(world.ctx("ada"), room, "Ship", call_id=await _live(db, room))
    await db.execute(update(Conversation).where(Conversation.id == room).values(is_archived=True))
    everybody = room_call_module.conversation_repo.users_by_id

    async def without_grace(session: AsyncSession, ids: Any) -> dict[uuid.UUID, Any]:
        found = await everybody(session, ids)
        return {one: user for one, user in found.items() if one != world.id("grace")}

    with patch.object(room_call_module.conversation_repo, "users_by_id", without_grace):
        await service.leave(org, room, "tab-a")
        await service.leave(org, room, "tab-g")
    assert await _said(db, world) == ["📞 1 min · Ada\n\nShip"]
    [mark] = await db.scalars(select(RoomMark))
    assert mark.marked_by == world.id("ada")


async def test_the_decision_is_whoever_wrote_the_notes_last(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room, org = world.room.id, world.organization.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.join(world.ctx("grace"), room, "tab-g")
    await service.take_notes(world.ctx("grace"), room, "Draft", call_id=await _live(db, room))
    await service.take_notes(world.ctx("ada"), room, "Ship", call_id=await _live(db, room))
    await service.leave(org, room, "tab-a")
    await service.leave(org, room, "tab-g")
    [mark] = await db.scalars(select(RoomMark))
    assert mark.marked_by == world.id("ada")


async def test_a_call_outlives_a_redis_that_does_not_answer(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room, org = world.room.id, world.organization.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.join(world.ctx("grace"), room, "tab-g")
    store.fail = True
    assert await service.live(room) is None
    await service.leave(org, room, "tab-g")
    store.fail = False
    assert await service.live(room) is not None


async def test_a_call_nobody_is_left_to_name_keeps_no_decision(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room, org = world.room.id, world.organization.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.take_notes(world.ctx("ada"), room, "Ship", call_id=await _live(db, room))
    await db.execute(update(RoomCall).values(notes_by=None))
    db.expire_all()
    with patch.object(
        room_call_module.conversation_repo, "users_by_id", AsyncMock(return_value={})
    ):
        await service.leave(org, room, "tab-a")
    assert list(await db.scalars(select(RoomMark))) == []


async def test_a_withdrawn_call_message_is_not_written_again(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room, org = world.room.id, world.organization.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.take_notes(world.ctx("ada"), room, "Ship", call_id=await _live(db, room))
    [message] = await db.scalars(
        select(Message).where(Message.conversation_id == room, Message.role == "user")
    )
    message.room_removed, message.content = True, ""
    await db.flush()
    await service.leave(org, room, "tab-a")
    assert await _said(db, world) == [""]
    assert (await RoomActivityService(db).read(world.ctx("grace"), room)).calls == []


async def test_people_talk_in_a_room_whose_messages_are_full(
    db: AsyncSession, store: _Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room, org = world.room.id, world.organization.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.take_notes(world.ctx("ada"), room, "Ship", call_id=await _live(db, room))
    monkeypatch.setattr(settings, "ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION", 1)
    await service.leave(org, room, "tab-a")
    # The notes stay with the call even where the message cannot hold them.
    assert await _said(db, world) == ["📞 1 min · Ada"]
    assert (await RoomActivityService(db).read(world.ctx("grace"), room)).calls[0].notes == "Ship"
    await service.join(world.ctx("ada"), room, "tab-b")
    assert await service.live(room) is not None
    await service.leave(org, room, "tab-b")
    assert len(await _said(db, world)) == 1


async def test_the_room_sees_how_far_its_members_have_read(db: AsyncSession, store: _Store) -> None:
    world = await room_world(db)
    room, org = world.room.id, world.organization.id
    await world.say("ada", "Ready?")
    read = ConversationService(db).mark_read
    with patch("app.services.conversation.spawn_after_commit") as spawned:
        await read(room, organization_id=org, user_id=world.id("grace"), ctx=world.ctx("grace"))
        [told] = [call.args[1] for call in spawned.call_args_list]
        await told
    event = json.loads(store.published[-1][1])
    assert (event["type"], event["reader"]["name"]) == (chat_room.READ, "Grace")
    [reader] = (await RoomActivityService(db).read(world.ctx("ada"), room)).readers
    assert (reader.name, reader.read_at.isoformat()) == (
        "Grace",
        datetime.fromisoformat(event["reader"]["read_at"]).isoformat(),
    )
    # Not the reader's own, and not somebody's who has left.
    assert (await RoomActivityService(db).read(world.ctx("grace"), room)).readers == []
    await db.execute(
        delete(ConversationMember).where(ConversationMember.user_id == world.id("grace"))
    )
    assert (await RoomActivityService(db).read(world.ctx("ada"), room)).readers == []
