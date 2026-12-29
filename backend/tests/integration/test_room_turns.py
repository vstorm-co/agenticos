"""An agent asked in a room, against real rows (#3902, stage 3).

A member who names an agent with `@` adds a turn to the room: the one write a
room's members share, as a project's members share their chat's. Nothing else
about the room is theirs to change through the conversation routes, and nobody
outside it adds a turn. The model reads the room as people talking, each line
under its author's name, and the run is told it is a room so it remembers the
room rather than the person who asked.
"""

import uuid
from datetime import UTC, datetime

import pytest
from pydantic_ai.messages import ModelRequest, UserPromptPart
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import BadRequestError, NotFoundError
from app.db.models.agent import Agent
from app.db.models.conversation import Message, ToolCall
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.schemas.conversation import ConversationCreate, MessageCreate
from app.schemas.room import RoomCreate, RoomMessagePost, RoomUpdate
from app.services.agent_runner import AgentRunnerService
from app.services.chat_participants import ChatParticipantService
from app.services.conversation import ConversationService
from app.services.room import RoomService
from app.services.authz.types import Principal, Execution, Credential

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

    def ctx(self, name: str) -> Principal:
        return Principal(
            user_id=self.people[name].id,
            organization_id=self.organization.id,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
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


async def test_a_room_never_replays_private_tools_to_another_model(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    room = await RoomService(db).create(org.ctx("ada"), RoomCreate(name="Launch"))
    answer = Message(conversation_id=room.id, role="assistant", content="Done")
    db.add(answer)
    await db.flush()
    for visibility in ("private", "redacted", None):
        label = visibility or "public"
        db.add(
            ToolCall(
                message_id=answer.id,
                tool_call_id=label,
                tool_name=f"lookup_{label}",
                args={"key": f"arg_{label}"},
                result=f"result_{label}",
                status="completed",
                ui_visibility=visibility,
                started_at=datetime.now(UTC),
            )
        )
    await db.flush()
    history = await ConversationService(db).model_history(
        room.id, limit=20, include_transcript_tools=True
    )
    replay = str(list(history))
    assert "result_public" in replay
    for hidden in ("private", "redacted"):
        assert f"lookup_{hidden}" not in replay
        assert f"arg_{hidden}" not in replay
        assert f"result_{hidden}" not in replay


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


async def _agent(db: AsyncSession, org: _Org, name: str) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=org.organization.id,
        owner_user_id=org.id("ada"),
        name=name,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        draft_spec=AgentSpec(name=name).model_dump(mode="json"),
        visibility=Visibility.PRIVATE.value,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _seat(db: AsyncSession, org: _Org, room_id: uuid.UUID, agent: Agent) -> None:
    """Ask `agent` in the room, as the socket's turn does before it writes the prompt."""
    await ChatParticipantService(db).reserve(
        conversation_id=room_id, organization_id=org.organization.id, agent_ids=[agent.id]
    )


async def test_a_room_takes_no_more_agents_than_the_organization_allows(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace")
    org.organization.max_agents_per_chat = 1
    room = await RoomService(db).create(
        org.ctx("ada"),
        RoomCreate(name="Launch", visibility="private", member_ids=[org.id("grace")]),
    )
    writer, reviewer = await _agent(db, org, "Writer"), await _agent(db, org, "Reviewer")
    await ConversationService(db).add_message(
        room.id,
        MessageCreate(role="assistant", content="Drafted.", agent_id=writer.id),
        organization_id=org.organization.id,
    )

    # The seats are the room's, whoever asks: Grace's question took none of Ada's.
    with pytest.raises(BadRequestError, match="This room can have 1 agents at most") as refused:
        await _seat(db, org, room.id, reviewer)
    assert refused.value.details == {"max_agents_per_chat": 1, "taking_part": 1}
    # An agent that already answered here is asked again past the limit.
    await _seat(db, org, room.id, writer)


async def test_a_room_counts_an_agent_asked_before_it_answers(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    org.organization.max_agents_per_chat = 1
    room = await RoomService(db).create(
        org.ctx("ada"), RoomCreate(name="Launch", visibility="open")
    )
    writer, reviewer = await _agent(db, org, "Writer"), await _agent(db, org, "Reviewer")

    await _seat(db, org, room.id, writer)
    with pytest.raises(BadRequestError, match="room"):
        await _seat(db, org, room.id, reviewer)
