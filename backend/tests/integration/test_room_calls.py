"""Voice calls in a room, against real rows (#3902).

Redis is an in-memory stand-in for who is in the call. What is proved is who may
join, that two people at once share one call, and what the room keeps afterwards.
"""

import uuid
from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.redis import RedisClient
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ExternalServiceError,
    NotFoundError,
)
from app.db.models.conversation import Conversation, Message
from app.db.models.organization import OrganizationMember
from app.db.models.room_activity import RoomCall
from app.services import chat_room
from app.services.room_activity import RoomActivityService
from app.services.room_call import PEOPLE_MAX, RoomCallService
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

    noted = await service.take_notes(world.ctx("grace"), room, " Ship\non Friday ")
    assert noted.notes == "Ship\non Friday"
    seen = (await RoomActivityService(db).read(world.ctx("ada"), room)).call
    assert seen is not None and seen.notes == "Ship\non Friday"

    await service.leave(org, room, "tab-a")
    assert await _said(db, world) == []
    await service.leave(org, room, "tab-g")
    assert await _said(db, world) == ["📞 1 min · Ada, Grace\n\nShip\non Friday"]
    activity = await RoomActivityService(db).read(world.ctx("ada"), room)
    assert activity.call is None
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
        await service.take_notes(world.ctx("ada"), room, "x")
    await service.join(world.ctx("ada"), room, "tab-a")
    with pytest.raises(AuthorizationError):
        await service.take_notes(world.ctx("grace"), room, "x")


async def test_somebody_alone_who_wrote_nothing_held_no_call(
    db: AsyncSession, store: _Store
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    await service.join(world.ctx("ada"), world.room.id, "tab-a")
    await service.leave(world.organization.id, world.room.id, "tab-a")
    assert await _said(db, world) == []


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
    assert await _said(db, world) == ["📞 Ada, Grace"]
    assert await db.scalar(select(func.count()).select_from(RoomCall)) == 2


async def test_a_full_call_and_a_missing_redis_are_refused(db: AsyncSession, store: _Store) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room = world.room.id
    for number in range(PEOPLE_MAX):
        await chat_room.call_join(str(room), uuid.uuid4(), f"tab-{number}")
    assert await service.live(room) is None
    with pytest.raises(BadRequestError, match="full"):
        await service.join(world.ctx("ada"), room, "tab-a")
    chat_room.configure(None)
    with pytest.raises(ExternalServiceError):
        await service.join(world.ctx("ada"), room, "tab-a")


async def test_a_call_that_can_leave_no_message_still_ends(db: AsyncSession, store: _Store) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room, org = world.room.id, world.organization.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.join(world.ctx("grace"), room, "tab-g")
    await db.execute(update(Conversation).where(Conversation.id == room).values(is_archived=True))
    await service.leave(org, room, "tab-a")
    await service.leave(org, room, "tab-g")
    await db.execute(update(Conversation).where(Conversation.id == room).values(is_archived=False))

    # And once more, with whoever would sign it gone from the organization.
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.join(world.ctx("grace"), room, "tab-g")
    member = await db.scalar(
        select(OrganizationMember).where(OrganizationMember.user_id == world.id("grace"))
    )
    await db.delete(member)
    await db.flush()
    await service.leave(org, room, "tab-a")
    await service.leave(org, room, "tab-g")
    assert await _said(db, world) == []
    assert await db.scalar(select(func.count()).where(RoomCall.ended_at.is_(None))) == 0


async def test_a_call_whose_message_is_already_gone_marks_no_decision(
    db: AsyncSession, store: _Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = await room_world(db)
    service = RoomCallService(db)
    room, org = world.room.id, world.organization.id
    await service.join(world.ctx("ada"), room, "tab-a")
    await service.join(world.ctx("grace"), room, "tab-g")
    await service.take_notes(world.ctx("grace"), room, "Ship on Friday")
    monkeypatch.setattr(
        "app.services.room_call.conversation_repo.get_message_by_id", AsyncMock(return_value=None)
    )
    await service.leave(org, room, "tab-a")
    await service.leave(org, room, "tab-g")
    assert len(await _said(db, world)) == 1
    assert (await RoomActivityService(db).read(world.ctx("ada"), room)).decisions == []
