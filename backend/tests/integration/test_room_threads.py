"""Threads in a room, against real rows (#3902, stage 4).

A reply in a room opens a thread under the message it answers, and a thread is
one level deep: a reply to a reply belongs to the same thread. Under an agent's
message a reply is a question to that agent, so it is never posted as people's
talk; the agent answers it without being named. An agent starts from the
thread and the room as it stood when the thread began, and reads anything else in
the room - other threads, any file - with its own tools (`test_room_reader.py`).
"""

import uuid
from collections.abc import Sequence

import pytest
from pydantic_ai.messages import ModelRequest, UserPromptPart
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import BadRequestError
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.conversation import Conversation
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.repositories import conversation as conversation_repo
from app.repositories import message_reaction
from app.repositories import room as room_repo
from app.schemas.conversation import ConversationCreate, MessageCreate
from app.schemas.room import RoomCreate, RoomMessagePost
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


async def _agent(db: AsyncSession, org: _Org, owner: str, name: str) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=org.organization.id,
        owner_user_id=org.id(owner),
        name=name,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        draft_spec=AgentSpec(name=name).model_dump(mode="json"),
        visibility=Visibility.PRIVATE.value,
    )
    db.add(agent)
    await db.flush()
    return agent


async def _room(db: AsyncSession, org: _Org, *members: str) -> uuid.UUID:
    room = await RoomService(db).create(
        org.ctx("ada"),
        RoomCreate(
            name=f"Launch {uuid.uuid4().hex[:6]}",
            visibility="private",
            member_ids=[org.id(name) for name in members],
        ),
    )
    return room.id


async def _answer(
    db: AsyncSession, room_id: uuid.UUID, agent: Agent, content: str, thread: uuid.UUID | None
) -> uuid.UUID:
    """An agent's answer, written as a run writes it: no person behind the call."""
    message = await ConversationService(db).add_message(
        room_id,
        MessageCreate(
            role="assistant", content=content, agent_id=agent.id, reply_to_message_id=thread
        ),
        organization_id=agent.organization_id,
    )
    return message.id


def _said(history: Sequence[object]) -> list[str]:
    return [
        part.content
        for message in history
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart) and isinstance(part.content, str)
    ]


async def test_a_reply_to_a_reply_stays_in_the_first_messages_thread(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    room_id = await _room(db, org, "grace")
    rooms = RoomService(db)
    root, _ = await rooms.post_message(org.ctx("ada"), room_id, RoomMessagePost(content="Friday?"))
    reply, _ = await rooms.post_message(
        org.ctx("grace"),
        room_id,
        RoomMessagePost(content="Works for me", reply_to_message_id=root.id),
    )

    deeper, _ = await rooms.post_message(
        org.ctx("ada"),
        room_id,
        RoomMessagePost(content="Great", reply_to_message_id=reply.id),
    )
    # A turn takes the same path, as the socket writes it.
    turn = await ConversationService(db).add_message(
        room_id,
        MessageCreate(role="user", content="@Scout book it", reply_to_message_id=reply.id),
        organization_id=org.organization.id,
        user_id=org.id("grace"),
        agent_turn=True,
    )
    with pytest.raises(BadRequestError, match="through the room"):
        await ConversationService(db).add_message(
            room_id,
            MessageCreate(role="user", content="external append"),
            organization_id=org.organization.id,
            user_id=org.id("grace"),
        )

    assert deeper.reply_to is not None
    assert deeper.reply_to.message_id == root.id
    assert turn.reply_to_message_id == root.id


async def test_a_reply_in_a_chat_still_quotes_the_message_it_names(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    service = ConversationService(db)
    chat = (
        await service.create_conversation(
            ConversationCreate(
                title="Mine", user_id=org.id("ada"), organization_id=org.organization.id
            )
        )
    ).id
    first = await service.add_message(
        chat, MessageCreate(role="user", content="One"), organization_id=org.organization.id
    )
    second = await service.add_message(
        chat,
        MessageCreate(role="user", content="Two", reply_to_message_id=first.id),
        organization_id=org.organization.id,
    )

    third = await service.add_message(
        chat,
        MessageCreate(role="user", content="Three", reply_to_message_id=second.id),
        organization_id=org.organization.id,
    )

    assert third.reply_to_message_id == second.id


async def test_people_cannot_talk_past_an_agent_in_its_thread(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    room_id = await _room(db, org, "grace")
    scout = await _agent(db, org, "ada", "Scout")
    answer = await _answer(db, room_id, scout, "Booked for Friday.", None)

    with pytest.raises(BadRequestError):
        await RoomService(db).post_message(
            org.ctx("grace"),
            room_id,
            RoomMessagePost(content="Thanks", reply_to_message_id=answer),
        )
    stored = await conversation_repo.get_recent_messages(db, room_id, limit=10)
    assert [row.id for row in stored] == [answer]


async def test_a_thread_under_an_agents_message_is_that_agents(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    other = await _org(db, "eve")
    room_id = await _room(db, org, "grace")
    elsewhere = await _room(db, org)
    scout = await _agent(db, org, "ada", "Scout")
    rooms = RoomService(db)
    answer = await _answer(db, room_id, scout, "Booked for Friday.", None)
    asked, _ = await rooms.post_message(org.ctx("ada"), room_id, RoomMessagePost(content="Friday?"))
    in_thread = await _answer(db, room_id, scout, "Friday is free.", asked.id)

    assert await rooms.thread_agent(org.organization.id, room_id, answer) == scout.id
    # The thread is a person's, even where an agent answered in it.
    assert await rooms.thread_agent(org.organization.id, room_id, asked.id) is None
    assert await rooms.thread_agent(org.organization.id, room_id, in_thread) is None
    assert await rooms.thread_agent(org.organization.id, elsewhere, answer) is None
    assert await rooms.thread_agent(other.organization.id, room_id, answer) is None
    assert await rooms.thread_agent(org.organization.id, room_id, uuid.uuid4()) is None


async def test_an_answer_under_a_question_stays_in_the_rooms_own_line(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    room_id = await _room(db, org)
    scout = await _agent(db, org, "ada", "Scout")
    question = await conversation_repo.create_message(
        db,
        conversation_id=room_id,
        role="user",
        content="@Scout Friday?",
        author_user_id=org.id("ada"),
        parts=[
            {"type": "mention", "mention_kind": "user", "mention_id": str(org.id("ada"))},
            {"type": "mention", "mention_kind": "participant", "mention_id": str(scout.id)},
        ],
    )
    run = AgentRun(
        organization_id=org.organization.id,
        agent_id=scout.id,
        user_id=org.id("ada"),
        conversation_id=room_id,
        room_prompt_id=question.id,
        was_in_room=True,
        status="completed",
    )
    db.add(run)
    await db.flush()
    answer = await conversation_repo.create_message(
        db,
        conversation_id=room_id,
        role="assistant",
        content="Friday is free.",
        agent_id=scout.id,
        run_id=run.id,
        reply_to_message_id=question.id,
    )
    await conversation_repo.create_message(
        db,
        conversation_id=room_id,
        role="user",
        content="Aside",
        author_user_id=org.id("ada"),
        reply_to_message_id=question.id,
    )
    later = await conversation_repo.create_message(
        db, conversation_id=room_id, role="user", content="Next", author_user_id=org.id("ada")
    )

    line = await conversation_repo.get_recent_room_messages(
        db, room_id, thread_root_id=None, limit=10
    )
    before = await conversation_repo.last_answer_before(
        db, room_id, later.ordinal, in_room=True, root_id=None
    )

    assert [row.content for row in line] == ["@Scout Friday?", "Friday is free.", "Next"]
    assert before is not None and before.id == answer.id
    # What is written under a question to an agent is said to that agent.
    assert await RoomService(db).thread_agent(org.organization.id, room_id, answer.id) == scout.id
    history, reply = await room_repo.case_messages(
        db,
        room_id=room_id,
        run_id=run.id,
        root_id=question.id,
        history_limit=5,
        reply_limit=5,
    )
    assert [row.id for row in history] == [question.id]
    assert [row.id for row in reply] == [answer.id]


async def test_an_agent_in_a_thread_reads_it_and_the_room_before_it(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    room_id = await _room(db, org, "grace")
    rooms = RoomService(db)
    await rooms.post_message(org.ctx("ada"), room_id, RoomMessagePost(content="Hello all"))
    root, _ = await rooms.post_message(org.ctx("ada"), room_id, RoomMessagePost(content="Friday?"))
    other, _ = await rooms.post_message(
        org.ctx("grace"), room_id, RoomMessagePost(content="Lunch?")
    )
    await rooms.post_message(
        org.ctx("ada"), room_id, RoomMessagePost(content="Yes", reply_to_message_id=other.id)
    )
    await rooms.post_message(
        org.ctx("grace"), room_id, RoomMessagePost(content="Monday", reply_to_message_id=root.id)
    )
    await rooms.post_message(org.ctx("ada"), room_id, RoomMessagePost(content="Later news"))

    service = ConversationService(db)
    in_thread = await service.model_history(room_id, limit=20, thread_root_id=root.id)
    in_room = await service.model_history(room_id, limit=20)

    assert _said(in_thread) == ["ada: Hello all", "ada: Friday?", "grace: Monday"]
    assert _said(in_room) == ["ada: Hello all", "ada: Friday?", "grace: Lunch?", "ada: Later news"]


async def test_reactions_follow_the_answer_on_the_same_room_line(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    room_id = await _room(db, org, "grace")
    room = await db.get(Conversation, room_id)
    assert room is not None
    root = await conversation_repo.create_message(
        db, conversation_id=room.id, role="assistant", content="Original"
    )
    other = await conversation_repo.create_message(
        db, conversation_id=room.id, role="user", content="Other"
    )
    sibling = await conversation_repo.create_message(
        db,
        conversation_id=room.id,
        role="assistant",
        content="Unrelated",
        reply_to_message_id=other.id,
    )
    await message_reaction.add(db, message_id=root.id, user_id=org.id("ada"), emoji="👍")
    await message_reaction.add(db, message_id=sibling.id, user_id=org.id("grace"), emoji="👎")
    for line in (None, root.id):
        prompt = await conversation_repo.create_message(
            db, conversation_id=room.id, role="user", content="Continue", reply_to_message_id=line
        )
        text = await ConversationService(db).model_text(prompt, room)
        assert "👍" in text
        assert "👎" not in text
