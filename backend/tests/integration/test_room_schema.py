"""What the schema itself refuses about rooms (#3902).

A room is a conversation with `kind = 'room'`, a name, a visibility and a
membership. Each rule below is a constraint rather than a service check, so a
mocked session cannot say whether it holds: a second room with the same name
in one organization, a member row pointing at a room in another organization,
and a room without a visibility have to be refused by Postgres.

Ordinary chats must be untouched by all of it: they keep `kind = 'chat'` by
default and any number of them may share a title.
"""

import uuid

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.conversation import Conversation
from app.db.models.conversation_member import ConversationMember
from app.db.models.organization import Organization
from app.db.models.project import Project
from app.db.models.user import User

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _user(db: AsyncSession) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _org(db: AsyncSession) -> Organization:
    founder = await _user(db)
    organization = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=founder.id,
    )
    db.add(organization)
    await db.flush()
    return organization


async def _room(
    db: AsyncSession,
    organization: Organization,
    *,
    title: str = "Launch",
    visibility: str | None = "open",
) -> Conversation:
    room = Conversation(
        id=uuid.uuid4(),
        organization_id=organization.id,
        kind="room",
        title=title,
        visibility=visibility,
    )
    db.add(room)
    await db.flush()
    return room


async def _refused(db: AsyncSession, row: object) -> None:
    """Flush `row` inside a savepoint and require the database to reject it."""
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(row)
            await db.flush()


async def test_retention_can_find_runs_referencing_a_deleted_room_prompt(db: AsyncSession) -> None:
    index = await db.scalar(
        text(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() "
            "AND tablename = 'agent_runs' AND indexname = 'ix_agent_runs_room_prompt_id'"
        )
    )
    assert index and "(room_prompt_id) WHERE (room_prompt_id IS NOT NULL)" in index


async def test_an_existing_conversation_is_an_ordinary_chat(db: AsyncSession) -> None:
    organization = await _org(db)
    owner = await _user(db)
    chat = Conversation(id=uuid.uuid4(), organization_id=organization.id, user_id=owner.id)
    db.add(chat)
    await db.flush()
    await db.refresh(chat)

    assert chat.kind == "chat"
    assert chat.visibility is None
    assert chat.description is None


async def test_a_room_needs_a_name_and_a_visibility_and_a_chat_has_none(
    db: AsyncSession,
) -> None:
    organization = await _org(db)

    await _refused(db, Conversation(organization_id=organization.id, kind="room", title="Launch"))
    await _refused(
        db, Conversation(organization_id=organization.id, kind="room", visibility="open")
    )
    await _refused(
        db,
        Conversation(organization_id=organization.id, kind="room", title="x", visibility="team"),
    )
    await _refused(db, Conversation(organization_id=organization.id, visibility="open"))
    await _refused(db, Conversation(organization_id=organization.id, kind="channel"))


async def test_an_open_room_name_is_taken_once_per_organization_whatever_its_case(
    db: AsyncSession,
) -> None:
    organization = await _org(db)
    other = await _org(db)
    await _room(db, organization, title="Launch")

    await _refused(
        db,
        Conversation(
            organization_id=organization.id, kind="room", title="LAUNCH", visibility="open"
        ),
    )
    # A conflict with an invisible room would reveal its name.
    assert (await _room(db, organization, title="LAUNCH", visibility="private")).id
    assert (await _room(db, organization, title="launch", visibility="private")).id
    # The same name in another organization is somebody else's room.
    assert (await _room(db, other, title="Launch")).id


async def test_chats_may_share_a_title_that_a_room_already_has(db: AsyncSession) -> None:
    organization = await _org(db)
    owner = await _user(db)
    await _room(db, organization, title="Launch")

    for _ in range(2):
        db.add(Conversation(organization_id=organization.id, user_id=owner.id, title="Launch"))
    await db.flush()

    titled = await db.scalars(
        select(Conversation.kind).where(
            Conversation.organization_id == organization.id, Conversation.title == "Launch"
        )
    )
    assert sorted(titled) == ["chat", "chat", "room"]


async def test_a_room_belongs_to_no_project(db: AsyncSession) -> None:
    """Every read of a project's chats would otherwise hand the room to its members."""
    organization = await _org(db)
    owner = await _user(db)
    project = Project(
        id=uuid.uuid4(), organization_id=organization.id, owner_user_id=owner.id, name="Atlas"
    )
    db.add(project)
    await db.flush()

    await _refused(
        db,
        Conversation(
            organization_id=organization.id,
            kind="room",
            title="Atlas",
            visibility="private",
            project_id=project.id,
        ),
    )


async def test_a_member_row_cannot_point_at_another_organizations_room(
    db: AsyncSession,
) -> None:
    organization = await _org(db)
    other = await _org(db)
    person = await _user(db)
    room = await _room(db, organization)

    await _refused(
        db,
        ConversationMember(
            organization_id=other.id, conversation_id=room.id, user_id=person.id, role="member"
        ),
    )


async def test_a_person_is_in_a_room_once_with_a_known_role(db: AsyncSession) -> None:
    organization = await _org(db)
    person = await _user(db)
    room = await _room(db, organization)
    db.add(
        ConversationMember(
            organization_id=organization.id,
            conversation_id=room.id,
            user_id=person.id,
            role="owner",
        )
    )
    await db.flush()

    await _refused(
        db,
        ConversationMember(
            organization_id=organization.id,
            conversation_id=room.id,
            user_id=person.id,
            role="member",
        ),
    )
    stranger = await _user(db)
    await _refused(
        db,
        ConversationMember(
            organization_id=organization.id,
            conversation_id=room.id,
            user_id=stranger.id,
            role="moderator",
        ),
    )


async def test_deleting_a_room_takes_its_members_and_deleting_a_person_keeps_the_room(
    db: AsyncSession,
) -> None:
    organization = await _org(db)
    creator = await _user(db)
    colleague = await _user(db)
    room = await _room(db, organization)
    for person, role in ((creator, "owner"), (colleague, "member")):
        db.add(
            ConversationMember(
                organization_id=organization.id,
                conversation_id=room.id,
                user_id=person.id,
                role=role,
            )
        )
    await db.flush()

    # Deleted in SQL, as the cascades are the database's: the ORM would load and
    # delete the user's relationships itself and prove nothing about the schema.
    await db.execute(delete(User).where(User.id == creator.id))
    assert await db.scalar(select(Conversation.id).where(Conversation.id == room.id))
    members = await db.scalars(
        select(ConversationMember.user_id).where(ConversationMember.conversation_id == room.id)
    )
    assert list(members) == [colleague.id]

    await db.execute(delete(Conversation).where(Conversation.id == room.id))
    remaining = await db.scalars(
        select(ConversationMember).where(ConversationMember.conversation_id == room.id)
    )
    assert list(remaining) == []
