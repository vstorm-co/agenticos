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
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.exceptions import AuthorizationError, NotFoundError
from app.db.models.conversation import Conversation
from app.db.models.conversation_member import ConversationMember
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.main import app
from app.repositories import conversation as conversation_repo
from app.repositories import conversation_search as search_repo
from app.repositories import room as room_repo
from app.services import conversation_search
from app.services.authz.types import Credential, Execution, Principal
from app.services.conversation import ConversationService
from app.services.conversation_share import ConversationShareService
from app.services.room import RoomService
from app.services.task_access import scope_allows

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
        return Principal(
            user_id=user.id,
            organization_id=self.organization.id,
            active_member_role=role,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )


async def _org(db: AsyncSession) -> _Org:
    owner, member, outsider = await _user(db), await _user(db), await _user(db)
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(organization)
    await db.flush()
    for person in (owner, member, outsider):
        db.add(
            OrganizationMember(
                organization_id=organization.id,
                user_id=person.id,
                role="owner" if person is owner else "member",
            )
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


async def test_disabling_rooms_refuses_existing_rooms_until_reenabled(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, mock_redis: MagicMock
) -> None:
    org = await _org(db)
    other = await _org(db)
    rooms = RoomService(db)
    org_id = org.organization.id
    owner = org.ctx(org.owner, "owner")
    room = await _room(db, org, title="Launch", visibility="private")
    await rooms.join_global(org_id)
    global_room = await room_repo.global_room(db, org_id)
    assert global_room is not None
    dm = await rooms.direct(owner, org.member.id)
    chat = Conversation(organization_id=org_id, user_id=org.owner.id, title="Private chat")
    db.add(chat)
    await db.flush()

    room_ids = {room.id, global_room.id, dm.id}
    messages = {}
    for conversation_id in room_ids | {chat.id}:
        message = await conversation_repo.create_message(
            db, conversation_id=conversation_id, role="user", content="A searchable lighthouse"
        )
        messages[str(conversation_id)] = (str(message.id), message.content)

    context = owner

    @asynccontextmanager
    async def search_session() -> AsyncIterator[AsyncSession]:
        yield db

    monkeypatch.setattr(conversation_search, "get_db_context", search_session)
    for dependency, override in (
        (deps.get_db_session, lambda: db),
        (deps.get_redis, lambda: mock_redis),
        (deps.get_auth_context, lambda: context),
        (deps.get_path_org_context, lambda: context),
        (deps.get_current_user, lambda: org.owner),
        (deps.get_active_organization, lambda: org.organization),
    ):
        monkeypatch.setitem(app.dependency_overrides, dependency, override)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1") as http:

        async def search() -> set[str]:
            response = await http.get("/conversations/search", params={"query": "lighthouse"})
            assert response.status_code == 200, response.text
            return {item["conversation_id"] for item in response.json()["items"]}

        async def transcript(conversation_id: str) -> Response:
            return await http.get(f"/conversations/{conversation_id}/messages")

        async def assert_transcripts() -> None:
            for conversation_id, expected in messages.items():
                response = await transcript(conversation_id)
                assert response.status_code == 200, response.text
                assert response.json()["requires_rooms"] == (conversation_id != str(chat.id))
                assert [(item["id"], item["content"]) for item in response.json()["items"]] == [
                    expected
                ]

        assert await search() == set(messages)
        await assert_transcripts()
        for room_id in room_ids:
            assert await scope_allows(db, owner, "room", room_id, edit=False)
        settings_path = f"/orgs/{org_id}"
        disabled = await http.patch(settings_path, json={"rooms_enabled": False})
        assert (await http.get("/rooms")).status_code == 403
        assert disabled.status_code == 200, disabled.text
        assert disabled.json()["rooms_enabled"] is False
        assert (await http.post("/rooms", json={"name": "New"})).status_code == 403
        assert (
            await http.post("/rooms/direct", json={"user_id": str(org.member.id)})
        ).status_code == 403
        for room_id in room_ids:
            assert (await http.get(f"/rooms/{room_id}")).status_code == 404
            assert (await transcript(str(room_id))).status_code == 404
            assert not await scope_allows(db, owner, "room", room_id, edit=False)
        assert await search() == {str(chat.id)}

        context = other.ctx(other.owner, "owner")
        assert (await http.get("/rooms")).status_code == 200
        context = org.ctx(org.member)
        assert (await http.patch(settings_path, json={"rooms_enabled": True})).status_code == 403

        newcomer = await _user(db)
        db.add(OrganizationMember(organization_id=org_id, user_id=newcomer.id, role="member"))
        await db.flush()
        await rooms.join_global(org_id, newcomer.id)

        context = owner
        unchanged = await http.patch(settings_path, json={"rooms_enabled": None})
        assert unchanged.json()["rooms_enabled"] is False
        enabled = await http.patch(settings_path, json={"rooms_enabled": True})
        assert enabled.status_code == 200, enabled.text
        assert enabled.json()["rooms_enabled"] is True
        listed = await http.get("/rooms")
        assert {item["id"] for item in listed.json()["items"]} == {str(id_) for id_ in room_ids}
        assert await search() == set(messages)
        await assert_transcripts()
        assert await rooms.has_member(org_id, global_room.id, newcomer.id)
