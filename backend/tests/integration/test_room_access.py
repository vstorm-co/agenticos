"""Who reaches a room, asked every way the platform asks (#3902).

A room is read by its members and nobody else, open or private: an open room
can be found and joined, never read from outside. That one rule is answered in
several places - opening a conversation, the notification batch, the readers of
a mention, the search an agent runs for a person - two of them in Python and one
in SQL, and they must agree. A room that one of them admits and another refuses
is a room somebody lists and cannot open, or searches into and cannot see.

Nobody writes to a room through the conversation routes, its own owner
included: a member's message is a `room_message` frame on the chat socket, and
renaming, archiving and deleting go through the room's own routes.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, NotFoundError
from app.db.models.conversation import Conversation
from app.db.models.conversation_member import ConversationMember
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import conversation as conversation_repo
from app.repositories import conversation_search as search_repo
from app.services.conversation import ConversationService
from app.services.conversation_share import ConversationShareService
from app.services.authz.types import Principal, Execution, Credential

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _user(db: AsyncSession) -> User:
    user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    return user


class _Org:
    """An organization with a room owner, a room member and a colleague outside."""

    def __init__(self, organization: Organization, owner: User, member: User, outsider: User):
        self.organization = organization
        self.owner = owner
        self.member = member
        self.outsider = outsider

    def ctx(self, user: User, role: str = "member") -> Principal:
        return Principal(user_id=user.id, organization_id=self.organization.id, active_member_role=role, account_is_app_admin=False, execution=Execution.REQUEST, credential=Credential.SESSION, impersonator_id=None, key_scopes=None, deployment_admin_granted=False)


async def _org(db: AsyncSession) -> _Org:
    owner, member, outsider = await _user(db), await _user(db), await _user(db)
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(organization)
    await db.flush()
    for person in (owner, member, outsider):
        db.add(
            OrganizationMember(organization_id=organization.id, user_id=person.id, role="member")
        )
    await db.flush()
    return _Org(organization, owner, member, outsider)


async def _room(db: AsyncSession, org: _Org, *, title: str, visibility: str) -> Conversation:
    room = Conversation(
        organization_id=org.organization.id, kind="room", title=title, visibility=visibility
    )
    db.add(room)
    await db.flush()
    for person, role in ((org.owner, "owner"), (org.member, "member")):
        db.add(
            ConversationMember(
                organization_id=org.organization.id,
                conversation_id=room.id,
                user_id=person.id,
                role=role,
            )
        )
    await db.flush()
    return room


async def _opens(service: ConversationService, org: _Org, room: Conversation, user: User) -> bool:
    try:
        await service.get_conversation(
            room.id,
            organization_id=org.organization.id,
            user_id=user.id,
            ctx=org.ctx(user),
            include_favourite=False,
        )
    except NotFoundError:
        return False
    return True


@pytest.mark.parametrize("visibility", ["open", "private"])
async def test_only_a_rooms_members_read_it_whether_open_or_private(
    db: AsyncSession, visibility: str
) -> None:
    org = await _org(db)
    room = await _room(db, org, title="Launch", visibility=visibility)
    service = ConversationService(db)

    assert await _opens(service, org, room, org.owner)
    assert await _opens(service, org, room, org.member)
    assert not await _opens(service, org, room, org.outsider)


async def test_a_room_is_missing_to_another_organization_whoever_asks(db: AsyncSession) -> None:
    org = await _org(db)
    elsewhere = await _org(db)
    room = await _room(db, org, title="Launch", visibility="open")
    service = ConversationService(db)

    with pytest.raises(NotFoundError):
        await service.get_conversation(
            room.id,
            organization_id=elsewhere.organization.id,
            user_id=org.owner.id,
            ctx=elsewhere.ctx(org.owner),
        )


async def test_nobody_manages_a_room_through_the_conversation_routes(db: AsyncSession) -> None:
    """Its owner included: management is `/rooms`. A member's turn is the one write
    a room's members share, in `test_room_turns`."""
    org = await _org(db)
    room = await _room(db, org, title="Launch", visibility="private")
    service = ConversationService(db)

    for person in (org.owner, org.member, org.outsider):
        with pytest.raises(NotFoundError):
            await service.get_conversation(
                room.id,
                organization_id=org.organization.id,
                user_id=person.id,
                for_write=True,
                ctx=org.ctx(person),
            )


async def test_the_notification_batch_and_a_mentions_readers_are_the_members(
    db: AsyncSession,
) -> None:
    org = await _org(db)
    open_room = await _room(db, org, title="Launch", visibility="open")
    private_room = await _room(db, org, title="Board", visibility="private")
    service = ConversationService(db)
    ids = {open_room.id, private_room.id}

    assert await service.visible_conversation_ids(org.ctx(org.member), ids) == ids
    assert await service.visible_conversation_ids(org.ctx(org.outsider), ids) == set()
    assert await service.readers_among(
        private_room, [org.owner.id, org.member.id, org.outsider.id]
    ) == {org.owner.id, org.member.id}


async def test_search_reads_the_same_rooms_a_person_can_open(db: AsyncSession) -> None:
    """The SQL predicate and `_may_read` answer one question; a drift is a leak or a 404."""
    org = await _org(db)
    rooms = [
        await _room(db, org, title="Launch", visibility="open"),
        await _room(db, org, title="Board", visibility="private"),
    ]
    service = ConversationService(db)

    for person in (org.owner, org.member, org.outsider):
        searched = set(
            await db.scalars(
                select(Conversation.id).where(
                    Conversation.organization_id == org.organization.id,
                    search_repo.readable_by(person.id, (), ()),
                )
            )
        )
        opened = {room.id for room in rooms if await _opens(service, org, room, person)}
        assert searched == opened, person


async def test_a_room_is_not_in_its_members_chat_list(db: AsyncSession) -> None:
    """Rooms have their own list; the chat list is a person's own threads."""
    org = await _org(db)
    await _room(db, org, title="Launch", visibility="open")

    listed = await conversation_repo.get_conversations_by_user(
        db, org.member.id, organization_id=org.organization.id
    )
    assert listed == []


async def test_a_room_is_a_shared_destination_for_what_an_agent_quotes(
    db: AsyncSession,
) -> None:
    """Whatever an agent brings into a room, every member reads."""
    org = await _org(db)
    room = await _room(db, org, title="Launch", visibility="private")

    assert await search_repo.destination_is_shared(
        db, organization_id=org.organization.id, conversation_id=room.id
    )


async def test_runs_view_reads_a_room_as_it_reads_every_run(db: AsyncSession) -> None:
    """Decided on #3902: the operator lens over runs keeps reaching rooms."""
    org = await _org(db)
    room = await _room(db, org, title="Launch", visibility="private")
    service = ConversationService(db)

    assert await service.readable(org.ctx(org.outsider, role="operator"), [room.id]) == {room.id}
    assert await service.readable(org.ctx(org.outsider), [room.id]) == set()


@pytest.mark.parametrize("generate_link", [False, True])
async def test_a_room_cannot_be_shared_or_given_a_public_link(
    db: AsyncSession, generate_link: bool
) -> None:
    """Its members are its readers; a share or a link would be a second list."""
    org = await _org(db)
    room = await _room(db, org, title="Launch", visibility="private")

    with pytest.raises(AuthorizationError):
        await ConversationShareService(db).share_conversation(
            room.id,
            org.owner.id,
            shared_with=None if generate_link else org.outsider.id,
            generate_link=generate_link,
        )


async def test_a_members_metadata_says_the_conversation_is_a_room(db: AsyncSession) -> None:
    """The console closes the composer and draws the room's header from this field;
    a room read as a plain chat offers a box whose every message is refused."""
    from app.schemas.conversation import ConversationRead

    org = await _org(db)
    room = await _room(db, org, title="Launch", visibility="private")
    chat = Conversation(organization_id=org.organization.id, user_id=org.owner.id, title="Mine")
    db.add(chat)
    await db.flush()
    service = ConversationService(db)

    read_room = await service.get_metadata(
        room.id, organization_id=org.organization.id, user_id=org.member.id, ctx=org.ctx(org.member)
    )
    read_chat = await service.get_metadata(
        chat.id, organization_id=org.organization.id, user_id=org.owner.id, ctx=org.ctx(org.owner)
    )

    assert ConversationRead.model_validate(read_room).kind == "room"
    assert ConversationRead.model_validate(read_chat).kind == "chat"
