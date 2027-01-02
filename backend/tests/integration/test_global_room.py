"""The room every organization has, and what a room says when people come and go (#3902)."""

import uuid

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.organization import OrganizationMember
from app.repositories import conversation_repo, member_repo, room_repo
from app.schemas.organization import OrganizationCreate
from app.schemas.room import RoomCreate, RoomMembersAdd, RoomMessagePost, RoomUpdate
from app.services.authz.types import Credential, Execution, Principal
from app.services.member import MemberService, end_membership
from app.services.organization import OrganizationService
from app.services.room import RoomService
from tests.integration.test_rooms import _members, _org, _user

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _said(db: AsyncSession, room_id: uuid.UUID) -> list[tuple[str, uuid.UUID | None]]:
    """What the room says happened to its people, in order."""
    rows = await db.scalars(
        select(Message)
        .where(Message.conversation_id == room_id, Message.role == "system")
        .order_by(Message.ordinal)
    )
    return [((row.parts or [])[0]["status"], row.author_user_id) for row in rows]


async def _global(db: AsyncSession, organization_id: uuid.UUID) -> Conversation:
    room = await room_repo.global_room(db, organization_id)
    assert room is not None
    return room


async def test_a_new_organization_opens_with_its_room(db: AsyncSession) -> None:
    owner = await _user(db, "ada")
    org = await OrganizationService(db).create(OrganizationCreate(name="Acme"), owner.id)

    room = await _global(db, org.id)
    assert (room.title, room.visibility) == ("Global", "open")
    assert await _members(db, room.id) == {owner.id: "owner"}
    # Nobody joined it: it opened with them.
    assert await _said(db, room.id) == []


async def test_the_second_person_brings_the_room_and_everybody_is_in_it(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    owner = await member_repo.get(db, organization_id=org.organization.id, user_id=org.id("ada"))
    assert owner is not None
    owner.role = "owner"
    await db.flush()

    service = RoomService(db)
    await service.join_global(org.organization.id, org.id("grace"))
    await service.join_global(org.organization.id, org.id("grace"))

    room = await _global(db, org.organization.id)
    assert await _members(db, room.id) == {org.id("ada"): "owner", org.id("grace"): "member"}
    assert await _said(db, room.id) == [("joined", org.id("grace"))]
    listed = await service.get(org.ctx("grace"), room.id)
    assert (listed.is_global, listed.unread_count) == (True, 0)


async def test_an_open_room_called_global_keeps_its_name(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    service = RoomService(db)
    await service.create(org.ctx("ada"), RoomCreate(name="global"))
    await service.join_global(org.organization.id)
    assert (await _global(db, org.organization.id)).title == "Global 2"


async def test_nobody_leaves_closes_or_archives_it(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    await service.join_global(org.organization.id)
    room = await _global(db, org.organization.id)
    member = await db.get(ConversationMember, (room.id, org.id("ada")))
    assert member is not None
    member.role = "owner"
    await db.flush()
    ada = org.ctx("ada")

    with pytest.raises(BadRequestError):
        await service.leave(org.ctx("grace"), room.id)
    with pytest.raises(BadRequestError):
        await service.remove_member(ada, room.id, org.id("grace"))
    for change in (RoomUpdate(is_archived=True), RoomUpdate(visibility="private")):
        with pytest.raises(BadRequestError):
            await service.update(ada, room.id, change)
    assert (await service.update(ada, room.id, RoomUpdate(name="Everybody"))).name == "Everybody"


async def test_leaving_the_organization_leaves_the_room_even_as_its_last_member(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada")
    service = RoomService(db)
    await service.join_global(org.organization.id)
    room = await _global(db, org.organization.id)
    membership = await db.scalar(
        select(OrganizationMember).where(OrganizationMember.user_id == org.id("ada"))
    )
    assert membership is not None

    await end_membership(db, membership)

    assert await _members(db, room.id) == {}
    assert await _said(db, room.id) == [("left", org.id("ada"))]
    await db.refresh(room)
    assert (room.is_archived, room.visibility) == (False, "open")


async def test_the_room_stays_open_when_its_owner_was_the_last_one_in_it(
    db: AsyncSession,
) -> None:
    owner = await _user(db, "ada")
    org = await OrganizationService(db).create(OrganizationCreate(name="Acme"), owner.id)
    room = await _global(db, org.id)

    await RoomService(db).leave_organization(org.id, owner.id)

    assert await _members(db, room.id) == {}
    await db.refresh(room)
    assert (room.is_archived, room.visibility) == (False, "open")


async def test_a_room_says_who_joined_and_who_left(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace", "linus")
    ada, grace = org.ctx("ada"), org.ctx("grace")
    service = RoomService(db)
    room = await service.create(ada, RoomCreate(name="Launch"))

    await service.join(grace, room.id)
    await service.join(grace, room.id)
    await service.add_members(
        ada, room.id, RoomMembersAdd(user_ids=[org.id("linus"), org.id("grace")])
    )
    await service.leave(grace, room.id)
    await service.remove_member(ada, room.id, org.id("linus"))

    assert await _said(db, room.id) == [
        ("joined", org.id("grace")),
        ("joined", org.id("linus")),
        ("left", org.id("grace")),
        ("left", org.id("linus")),
    ]


async def test_what_a_room_says_is_nobodys_news_no_agents_history_and_no_thread(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace")
    ada = org.ctx("ada")
    service = RoomService(db)
    room = await service.create(ada, RoomCreate(name="Launch"))
    await service.join(org.ctx("grace"), room.id)

    assert (await service.get(ada, room.id)).unread_count == 0
    assert (
        await conversation_repo.get_recent_room_messages(db, room.id, thread_root_id=None, limit=10)
        == []
    )
    said = await db.scalar(select(Message.id).where(Message.conversation_id == room.id))
    with pytest.raises(BadRequestError):
        await service.post_message(
            ada, room.id, RoomMessagePost(content="Welcome", reply_to_message_id=said)
        )


async def test_the_room_is_handed_over_with_the_organization(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    organization, ada, grace = org.organization.id, org.id("ada"), org.id("grace")
    owner = await member_repo.get(db, organization_id=organization, user_id=ada)
    assert owner is not None
    owner.role = "owner"
    await db.flush()
    service, members = RoomService(db), MemberService(db)

    async def transfer(giver: uuid.UUID, taker: uuid.UUID) -> None:
        ctx = Principal(
            user_id=giver,
            organization_id=organization,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        await members.transfer_ownership(organization, taker, ctx=ctx)

    # An organization without its room yet has nothing to hand over there.
    await transfer(ada, grace)
    assert await room_repo.global_room(db, organization) is None
    await transfer(grace, ada)

    await service.join_global(organization)
    room = await _global(db, organization)
    assert await _members(db, room.id) == {ada: "owner", grace: "member"}
    await transfer(ada, grace)
    assert await _members(db, room.id) == {ada: "member", grace: "owner"}

    # Whoever is not in the room is not put in it by this.
    await db.execute(delete(ConversationMember).where(ConversationMember.user_id == ada))
    await transfer(grace, ada)
    assert await _members(db, room.id) == {grace: "member"}
