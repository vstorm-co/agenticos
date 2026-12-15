"""An agent asked in a room, against real rows (#3902, stage 3).

A member who names an agent with `@` adds a turn to the room: the one write a
room's members share, as a project's members share their chat's. Nothing else
about the room is theirs to change through the conversation routes, and nobody
outside it adds a turn. The model reads the room as people talking, each line
under its author's name, and the run is told it is a room so it remembers the
room rather than the person who asked.
"""

import uuid

import pytest
from pydantic_ai.messages import ModelRequest, UserPromptPart
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.schemas.conversation import ConversationCreate
from app.schemas.room import RoomCreate, RoomMessagePost, RoomUpdate
from app.services.agent_runner import AgentRunnerService
from app.services.conversation import ConversationService
from app.services.room import RoomService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _user(db: AsyncSession, name: str) -> User:
    user = User(
        email=f"{uuid.uuid4().hex}@example.com",
        full_name=name,
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


class _Org:
    def __init__(self, organization: Organization, people: dict[str, User]) -> None:
        self.organization = organization
        self.people = people

    def ctx(self, name: str) -> AuthContext:
        return AuthContext(
            user_id=self.people[name].id, organization_id=self.organization.id, role="member"
        )

    def id(self, name: str) -> uuid.UUID:
        return self.people[name].id


async def _org(db: AsyncSession, *names: str) -> _Org:
    people = {name: await _user(db, name) for name in names}
    organization = Organization(
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=next(iter(people.values())).id,
    )
    db.add(organization)
    await db.flush()
    for person in people.values():
        db.add(
            OrganizationMember(organization_id=organization.id, user_id=person.id, role="member")
        )
    await db.flush()
    return _Org(organization, people)


async def _turn(db: AsyncSession, org: _Org, name: str, room_id: uuid.UUID) -> None:
    """Resolve the room as somebody about to add a turn to it, as the socket does."""
    await ConversationService(db).get_conversation(
        room_id,
        organization_id=org.organization.id,
        user_id=org.id(name),
        for_write=True,
        turn=True,
        include_favourite=False,
        ctx=org.ctx(name),
    )


async def test_a_member_adds_a_turn_to_a_room_and_nothing_else(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace", "linus")
    room = await RoomService(db).create(
        org.ctx("ada"),
        RoomCreate(name="Launch", visibility="open", member_ids=[org.id("grace")]),
    )

    await _turn(db, org, "grace", room.id)
    # Renaming, archiving and deleting stay with `RoomService` and its owners.
    with pytest.raises(NotFoundError):
        await ConversationService(db).get_conversation(
            room.id,
            organization_id=org.organization.id,
            user_id=org.id("ada"),
            for_write=True,
            include_favourite=False,
            ctx=org.ctx("ada"),
        )
    # An open room is found and joined, not written in from outside.
    with pytest.raises(NotFoundError):
        await _turn(db, org, "linus", room.id)


async def test_an_archived_room_takes_no_turn(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Launch", visibility="private"))
    await service.update(org.ctx("ada"), room.id, RoomUpdate(is_archived=True))

    with pytest.raises(NotFoundError):
        await _turn(db, org, "ada", room.id)


async def test_nobody_in_another_organization_adds_a_turn(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    other = await _org(db, "eve")
    room = await RoomService(db).create(
        org.ctx("ada"), RoomCreate(name="Launch", visibility="open")
    )

    with pytest.raises(NotFoundError):
        await ConversationService(db).get_conversation(
            room.id,
            organization_id=other.organization.id,
            user_id=other.id("eve"),
            for_write=True,
            turn=True,
            include_favourite=False,
            ctx=other.ctx("eve"),
        )


async def test_a_room_reads_to_the_model_as_people_talking(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"),
        RoomCreate(name="Launch", visibility="private", member_ids=[org.id("grace")]),
    )
    await service.post_message(org.ctx("ada"), room.id, RoomMessagePost(content="Friday?"))
    await service.post_message(org.ctx("grace"), room.id, RoomMessagePost(content="Monday."))

    history = await ConversationService(db).model_history(room.id, limit=20)

    said = [
        part.content
        for message in history
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    ]
    assert said == ["ada: Friday?", "grace: Monday."]


async def test_a_room_is_told_apart_from_a_chat_and_from_another_organization(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada")
    other = await _org(db, "eve")
    room = await RoomService(db).create(
        org.ctx("ada"), RoomCreate(name="Launch", visibility="private")
    )
    chat = await ConversationService(db).create_conversation(
        ConversationCreate(title="Mine", user_id=org.id("ada"), organization_id=org.organization.id)
    )

    rooms = RoomService(db)
    assert await rooms.is_room(org.organization.id, room.id)
    assert not await rooms.is_room(org.organization.id, chat.id)
    assert not await rooms.is_room(other.organization.id, room.id)
    assert not await rooms.is_room(org.organization.id, uuid.uuid4())

    runner = AgentRunnerService(db)
    # Everybody in a room reads the answer, so the run treats it as read by others.
    assert await runner._read_by_others(org.ctx("ada"), room.id)
    assert not await runner._read_by_others(org.ctx("ada"), chat.id)
