"""Rooms against real rows: who creates, joins, manages and leaves them (#3902).

Membership is the whole of a room's access, so each test here is a statement
about who ends up in `conversation_members` and who is refused on the way. The
refusals answer as missing wherever the room is not the caller's to see: an open
room is visible to the whole organization, a private one to its members only.
"""

import asyncio
import contextlib
import uuid
from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
    RateLimitError,
)
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import room_repo
from app.schemas.room import RoomCreate, RoomMembersAdd, RoomMessagePost, RoomUpdate
from app.services import rate_limit
from app.services.authz.types import Credential, Execution, Principal
from app.services.organization import OrganizationService
from app.services.room import RoomService
from tests.integration.room_world import room_world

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

    def ctx(self, name: str, role: str = "member") -> Principal:
        return Principal(
            user_id=self.people[name].id,
            organization_id=self.organization.id,
            active_member_role=role,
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
    first = next(iter(people.values()))
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=first.id
    )
    db.add(organization)
    await db.flush()
    for person in people.values():
        db.add(
            OrganizationMember(organization_id=organization.id, user_id=person.id, role="member")
        )
    await db.flush()
    return _Org(organization, people)


async def _members(db: AsyncSession, room_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = await db.execute(
        select(ConversationMember.user_id, ConversationMember.role).where(
            ConversationMember.conversation_id == room_id
        )
    )
    return dict(rows.all())


async def test_the_creator_owns_a_new_room_and_the_people_named_are_in_it(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace", "linus")
    service = RoomService(db)

    room = await service.create(
        org.ctx("ada"),
        RoomCreate(
            name="Launch",
            description="Everything about the launch",
            visibility="private",
            member_ids=[org.id("grace"), org.id("ada"), org.id("grace")],
        ),
    )

    assert (room.name, room.visibility, room.my_role, room.member_count) == (
        "Launch",
        "private",
        "owner",
        2,
    )
    assert await _members(db, room.id) == {org.id("ada"): "owner", org.id("grace"): "member"}
    stored = await db.get(Conversation, room.id)
    assert stored is not None
    assert (stored.kind, stored.user_id) == ("room", None)


async def test_nobody_outside_the_organization_can_be_put_in_a_room(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    elsewhere = await _org(db, "eve")
    service = RoomService(db)

    with pytest.raises(BadRequestError) as refused:
        await service.create(
            org.ctx("ada"), RoomCreate(name="Launch", member_ids=[elsewhere.id("eve")])
        )
    assert refused.value.details["fields"][0]["field"] == "member_ids"
    assert await db.scalar(select(Conversation.id).where(Conversation.kind == "room")) is None


async def test_a_private_name_is_never_disclosed_by_a_conflict(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    ada, grace = org.ctx("ada"), org.ctx("grace")
    hidden = await service.create(ada, RoomCreate(name="Secret", visibility="private"))
    duplicate = await service.create(grace, RoomCreate(name="SECRET", visibility="private"))
    other = await service.create(grace, RoomCreate(name="Project"))
    assert (await service.update(grace, other.id, RoomUpdate(name="Secret"))).name == "Secret"
    with pytest.raises(AlreadyExistsError):
        await service.update(ada, hidden.id, RoomUpdate(visibility="open"))
    renamed = await service.update(ada, hidden.id, RoomUpdate(name="Visible", visibility="open"))
    assert renamed.visibility == "open"
    await service.update(grace, other.id, RoomUpdate(visibility="private", name="Visible"))
    assert (
        await service.update(grace, duplicate.id, RoomUpdate(visibility="open"))
    ).name == "SECRET"


async def test_a_private_room_admin_member_still_needs_ownership(db: AsyncSession) -> None:
    org = await _org(db, "ada", "boss")
    service = RoomService(db)
    owner = org.ctx("ada")
    admin = org.ctx("boss", role="admin")
    private = await service.create(
        owner, RoomCreate(name="Secret", visibility="private", member_ids=[org.id("boss")])
    )
    for archived in (True, False):
        with pytest.raises(AuthorizationError):
            await service.update(admin, private.id, RoomUpdate(is_archived=archived))
        await service.update(owner, private.id, RoomUpdate(is_archived=archived))


async def test_a_room_name_is_refused_when_another_room_has_it_in_any_case(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    await service.create(org.ctx("ada"), RoomCreate(name="Launch"))
    other = await service.create(org.ctx("grace"), RoomCreate(name="Board"))

    with pytest.raises(AlreadyExistsError):
        await service.create(org.ctx("grace"), RoomCreate(name="LAUNCH"))
    with pytest.raises(AlreadyExistsError):
        await service.update(org.ctx("grace"), other.id, RoomUpdate(name="launch"))
    # Renaming a room to its own name in another case is not a clash with itself.
    renamed = await service.update(org.ctx("grace"), other.id, RoomUpdate(name="BOARD"))
    assert renamed.name == "BOARD"


async def test_the_list_holds_my_rooms_and_the_open_ones_i_may_join(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    await service.create(org.ctx("ada"), RoomCreate(name="Open", visibility="open"))
    await service.create(org.ctx("ada"), RoomCreate(name="Secret", visibility="private"))
    shared = await service.create(
        org.ctx("ada"),
        RoomCreate(name="Shared", visibility="private", member_ids=[org.id("grace")]),
    )

    listed = await service.list_rooms(org.ctx("grace"))

    assert [(room.name, room.my_role) for room in listed.items] == [
        ("Open", None),
        ("Shared", "member"),
    ]
    assert listed.items[1].id == shared.id
    assert listed.total == 2
    ctx = org.ctx("grace")
    later = await service.list_rooms(ctx, skip=1, limit=1)
    assert later.total == 2 and later.items == [listed.items[1]]
    end = await service.list_rooms(ctx, skip=2, limit=1)
    assert end.total == 2 and not end.items
    mine = await service.list_rooms(ctx, joined=True)
    assert mine.total == 1 and mine.items == [listed.items[1]]
    discover = await service.list_rooms(ctx, joined=False)
    assert discover.total == 1 and discover.items == [listed.items[0]]
    await service.update(org.ctx("ada"), listed.items[0].id, RoomUpdate(is_archived=True))
    assert (await service.list_rooms(ctx, joined=False, include_archived=True)).total == 0


async def test_archiving_and_leaving_do_not_free_a_creator_slot(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    monkeypatch.setattr(settings, "ROOMS_MAX_PER_MEMBER", 1)
    private = await service.create(org.ctx("ada"), RoomCreate(name="Private", visibility="private"))
    await service.leave(org.ctx("ada"), private.id)
    with pytest.raises(BadRequestError, match="creation limit"):
        await service.create(org.ctx("ada"), RoomCreate(name="Again"))
    await service.create(org.ctx("grace"), RoomCreate(name="Other"))


async def test_room_creation_is_metered_even_for_invalid_invites(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rate_limit, "_redis", None)
    monkeypatch.setattr(rate_limit, "_floor", rate_limit.LocalWindows())
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    for _ in range(10):
        with pytest.raises(BadRequestError):
            await service.create(
                org.ctx("ada"), RoomCreate(name="Wrong", member_ids=[uuid.uuid4()])
            )
    with pytest.raises(RateLimitError) as refused:
        await service.create(org.ctx("ada"), RoomCreate(name="Again"))
    assert refused.value.details == {"retry_after_seconds": 3600}
    await service.create(org.ctx("grace"), RoomCreate(name="Other"))


async def test_a_private_room_is_missing_to_whoever_is_not_in_it(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Secret", visibility="private"))

    for call in (
        service.get(org.ctx("grace"), room.id),
        service.members(org.ctx("grace"), room.id),
        service.join(org.ctx("grace"), room.id),
        service.leave(org.ctx("grace"), room.id),
        service.update(org.ctx("grace"), room.id, RoomUpdate(name="Mine")),
        service.add_members(org.ctx("grace"), room.id, RoomMembersAdd(user_ids=[org.id("grace")])),
    ):
        with pytest.raises(NotFoundError):
            await call
    assert await _members(db, room.id) == {org.id("ada"): "owner"}


async def test_another_organizations_room_is_missing_even_to_its_owner(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    elsewhere = await _org(db, "eve")
    room = await RoomService(db).create(org.ctx("ada"), RoomCreate(name="Launch"))
    db.add(
        OrganizationMember(
            organization_id=elsewhere.organization.id, user_id=org.id("ada"), role="owner"
        )
    )
    await db.flush()
    in_the_other = Principal(
        user_id=org.id("ada"),
        organization_id=elsewhere.organization.id,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    with pytest.raises(NotFoundError):
        await RoomService(db).get(in_the_other, room.id)


async def test_an_open_room_is_joined_and_its_members_listed_only_after_joining(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))

    seen = await service.get(org.ctx("grace"), room.id)
    assert (seen.my_role, seen.member_count) == (None, 1)
    with pytest.raises(NotFoundError):
        await service.members(org.ctx("grace"), room.id)

    joined = await service.join(org.ctx("grace"), room.id)
    again = await service.join(org.ctx("grace"), room.id)

    assert (joined.my_role, again.member_count) == ("member", 2)
    members = await service.members(org.ctx("grace"), room.id)
    assert [(item.person.name, item.role) for item in members.items] == [
        ("ada", "owner"),
        ("grace", "member"),
    ]


async def test_an_archived_open_room_cannot_be_joined(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))
    await service.update(org.ctx("ada"), room.id, RoomUpdate(is_archived=True))

    with pytest.raises(NotFoundError):
        await service.join(org.ctx("grace"), room.id)
    assert (await service.list_rooms(org.ctx("grace"))).items == []
    archived = await service.list_rooms(org.ctx("ada"), include_archived=True)
    assert [room.name for room in archived.items] == ["Open"]


async def test_a_member_who_is_not_an_owner_manages_nothing(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace", "linus")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Launch", member_ids=[org.id("grace")])
    )

    for call in (
        service.update(org.ctx("grace"), room.id, RoomUpdate(name="Mine")),
        service.update(org.ctx("grace"), room.id, RoomUpdate(is_archived=True)),
        service.add_members(org.ctx("grace"), room.id, RoomMembersAdd(user_ids=[org.id("linus")])),
        service.remove_member(org.ctx("grace"), room.id, org.id("ada")),
    ):
        with pytest.raises(AuthorizationError):
            await call
    assert await _members(db, room.id) == {org.id("ada"): "owner", org.id("grace"): "member"}


async def test_an_owner_adds_and_removes_people_but_not_themselves(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace", "linus")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Launch", visibility="private"))

    added = await service.add_members(
        org.ctx("ada"), room.id, RoomMembersAdd(user_ids=[org.id("grace"), org.id("linus")])
    )
    assert added.total == 3
    await service.remove_member(org.ctx("ada"), room.id, org.id("linus"))
    with pytest.raises(BadRequestError):
        await service.remove_member(org.ctx("ada"), room.id, org.id("ada"))
    with pytest.raises(NotFoundError):
        await service.remove_member(org.ctx("ada"), room.id, org.id("linus"))

    assert await _members(db, room.id) == {org.id("ada"): "owner", org.id("grace"): "member"}


async def test_an_administrator_archives_a_room_they_are_not_in_and_changes_nothing_else(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "boss")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))
    admin = org.ctx("boss", role="admin")

    archived = await service.update(admin, room.id, RoomUpdate(is_archived=True))
    assert archived.is_archived
    with pytest.raises(NotFoundError):
        await service.update(admin, room.id, RoomUpdate(name="Renamed"))


async def test_an_admin_does_not_read_a_private_room_by_archiving_it(db: AsyncSession) -> None:
    org = await _org(db, "ada", "boss")
    service = RoomService(db)
    private = await service.create(org.ctx("ada"), RoomCreate(name="Secret", visibility="private"))
    with pytest.raises(NotFoundError):
        await service.update(
            org.ctx("boss", role="admin"), private.id, RoomUpdate(is_archived=True)
        )
    assert not (await service.get(org.ctx("ada"), private.id)).is_archived


async def test_restoring_an_open_room_requires_a_remaining_member(db: AsyncSession) -> None:
    org = await _org(db, "ada", "boss")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))
    admin = org.ctx("boss", role="admin")
    await service.update(admin, room.id, RoomUpdate(is_archived=True))
    assert not (await service.update(admin, room.id, RoomUpdate(is_archived=False))).is_archived
    await service.leave(org.ctx("ada"), room.id)
    with pytest.raises(NotFoundError):
        await service.update(admin, room.id, RoomUpdate(is_archived=False))
    with pytest.raises(NotFoundError):
        await service.join(admin, room.id)
    replacement = await service.create(admin, RoomCreate(name="OPEN"))
    assert replacement.id != room.id
    assert [
        member.person.user_id for member in (await service.members(admin, replacement.id)).items
    ] == [org.id("boss")]


async def test_an_archive_that_lost_its_members_to_a_cascade_stays_closed(db: AsyncSession) -> None:
    org = await _org(db, "ada", "boss")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))
    admin = org.ctx("boss", role="admin")
    await service.update(admin, room.id, RoomUpdate(is_archived=True))
    member = await db.scalar(
        select(ConversationMember).where(ConversationMember.conversation_id == room.id)
    )
    assert member is not None
    await db.delete(member)
    await db.flush()
    with pytest.raises(BadRequestError, match="empty room"):
        await service.update(admin, room.id, RoomUpdate(is_archived=False))


async def test_the_owner_leaving_hands_the_room_to_whoever_joined_first(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace", "linus")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))
    await service.join(org.ctx("grace"), room.id)
    await service.join(org.ctx("linus"), room.id)

    await service.leave(org.ctx("ada"), room.id)

    assert await _members(db, room.id) == {org.id("grace"): "owner", org.id("linus"): "member"}


async def test_the_last_person_leaving_archives_the_room_rather_than_deleting_it(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))

    await service.leave(org.ctx("ada"), room.id)

    stored = await db.get(Conversation, room.id)
    assert stored is not None
    assert stored.is_archived
    assert await _members(db, room.id) == {}


async def test_a_member_leaving_changes_no_ones_role(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Launch", member_ids=[org.id("grace")])
    )

    await service.leave(org.ctx("grace"), room.id)

    assert await _members(db, room.id) == {org.id("ada"): "owner"}


async def test_a_chat_is_not_a_room_to_the_room_routes(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    chat = Conversation(organization_id=org.organization.id, user_id=org.id("ada"), title="Mine")
    db.add(chat)
    await db.flush()

    with pytest.raises(NotFoundError):
        await RoomService(db).get(org.ctx("ada"), chat.id)


async def test_a_context_with_nobody_behind_it_opens_no_room(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    nobody = Principal(
        user_id=None,
        organization_id=org.organization.id,
        active_member_role="member",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )

    with pytest.raises(AuthorizationError):
        await RoomService(db).create(nobody, RoomCreate(name="Launch"))


async def test_somebody_who_never_joined_an_open_room_cannot_leave_it(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))

    with pytest.raises(NotFoundError):
        await service.leave(org.ctx("grace"), room.id)


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"name": None}, "name"),
        ({"visibility": None}, "visibility"),
        ({"is_archived": None}, "is_archived"),
    ],
)
async def test_a_room_cannot_be_left_without_a_name_a_visibility_or_an_archive_state(
    db: AsyncSession, change: dict[str, None], field: str
) -> None:
    """Each may be left out of a change, never sent empty."""
    org = await _org(db, "ada")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Launch"))

    with pytest.raises(BadRequestError) as refused:
        await service.update(org.ctx("ada"), room.id, RoomUpdate.model_validate(change))
    assert refused.value.details["fields"][0]["field"] == field


async def test_an_empty_change_answers_with_the_room_as_it_is(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Launch"))

    assert await service.update(org.ctx("ada"), room.id, RoomUpdate()) == room


async def test_adding_somebody_already_in_a_room_keeps_their_role(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Launch", member_ids=[org.id("grace")])
    )

    members = await service.add_members(
        org.ctx("ada"), room.id, RoomMembersAdd(user_ids=[org.id("ada"), org.id("grace")])
    )

    assert [(item.person.name, item.role) for item in members.items] == [
        ("ada", "owner"),
        ("grace", "member"),
    ]


async def test_a_name_taken_between_the_check_and_the_write_is_still_refused(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two people naming a room at once: the index decides, and says so as a 409."""
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    await service.create(org.ctx("ada"), RoomCreate(name="Launch"))
    other = await service.create(org.ctx("grace"), RoomCreate(name="Board"))
    monkeypatch.setattr(room_repo, "name_taken", AsyncMock(return_value=False))

    with pytest.raises(AlreadyExistsError):
        await service.create(org.ctx("grace"), RoomCreate(name="launch"))
    with pytest.raises(AlreadyExistsError):
        await service.update(org.ctx("grace"), other.id, RoomUpdate(name="LAUNCH"))
    # The savepoint kept the request's transaction usable for what follows.
    assert (await service.get(org.ctx("grace"), other.id)).name == "Board"


async def test_a_member_row_names_its_room_person_and_role(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    room = await RoomService(db).create(org.ctx("ada"), RoomCreate(name="Launch"))
    member = await db.get(ConversationMember, (room.id, org.id("ada")))

    assert repr(member) == f"<ConversationMember(room={room.id}, user={org.id('ada')}, role=owner)>"


async def test_leaving_the_organization_takes_somebody_out_of_its_rooms(db: AsyncSession) -> None:
    """A room keeps no one the organization has let go, and is never left with an
    owner nobody can act as: whoever joined first takes it over, and a room with
    nobody left in it is archived, as when its last member leaves it."""
    from app.services.member import end_membership

    org = await _org(db, "ada", "grace", "linus")
    elsewhere = await _org(db, "eve")
    service = RoomService(db)
    shared = await service.create(org.ctx("ada"), RoomCreate(name="Launch", visibility="private"))
    await service.add_members(
        org.ctx("ada"), shared.id, RoomMembersAdd(user_ids=[org.id("grace"), org.id("linus")])
    )
    alone = await service.create(org.ctx("ada"), RoomCreate(name="Notes"))
    joined = await service.create(org.ctx("grace"), RoomCreate(name="Board"))
    await service.join(org.ctx("ada"), joined.id)
    # The same person in another organization keeps their place there.
    db.add(
        OrganizationMember(
            organization_id=elsewhere.organization.id, user_id=org.id("ada"), role="member"
        )
    )
    await db.flush()
    theirs = await service.create(
        Principal(
            user_id=org.id("ada"),
            organization_id=elsewhere.organization.id,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        RoomCreate(name="Elsewhere"),
    )
    membership = await db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == org.organization.id,
            OrganizationMember.user_id == org.id("ada"),
        )
    )
    assert membership is not None

    await end_membership(db, membership)

    assert await _members(db, shared.id) == {
        org.id("grace"): "owner",
        org.id("linus"): "member",
    }
    assert await _members(db, joined.id) == {org.id("grace"): "owner"}
    assert await _members(db, alone.id) == {}
    archived = await db.get(Conversation, alone.id)
    assert archived is not None
    assert archived.is_archived
    assert await _members(db, theirs.id) == {org.id("ada"): "owner"}


async def test_deleting_an_account_steps_its_owner_out_of_every_room(db: AsyncSession) -> None:
    """An account's room memberships go by cascade with it, which no leaving ever
    sees; the deletion steps the person out first, in every organization, so a
    room they owned is handed on or archived rather than left with no owner."""
    from app.services.user import UserService

    # The first person creates the organization, and its sole owner cannot be
    # deleted; Ada is only a member of both, so her account can go.
    org = await _org(db, "boss", "ada", "grace", "linus")
    elsewhere = await _org(db, "eve")
    service = RoomService(db)
    shared = await service.create(org.ctx("ada"), RoomCreate(name="Launch", visibility="private"))
    await service.add_members(
        org.ctx("ada"), shared.id, RoomMembersAdd(user_ids=[org.id("grace"), org.id("linus")])
    )
    alone = await service.create(org.ctx("ada"), RoomCreate(name="Notes"))
    db.add(
        OrganizationMember(
            organization_id=elsewhere.organization.id, user_id=org.id("ada"), role="member"
        )
    )
    await db.flush()
    theirs = await service.create(
        Principal(
            user_id=org.id("ada"),
            organization_id=elsewhere.organization.id,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        RoomCreate(name="Elsewhere"),
    )

    await UserService(db).delete(org.id("ada"))

    assert await _members(db, shared.id) == {
        org.id("grace"): "owner",
        org.id("linus"): "member",
    }
    for room in (alone, theirs):
        kept = await db.get(Conversation, room.id)
        assert kept is not None
        assert kept.is_archived
        await db.refresh(kept)
        assert kept.room_creator_id is None
        assert await _members(db, room.id) == {}


async def test_room_mutations_are_metered_before_database_work(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rate_limit, "_redis", None)
    monkeypatch.setattr(rate_limit, "_floor", rate_limit.LocalWindows())
    org = await _org(db, "ada")
    service = RoomService(db)
    ctx = org.ctx("ada")
    room = await service.create(ctx, RoomCreate(name="Open"))
    checked = AsyncMock(wraps=service._require_colleagues)
    monkeypatch.setattr(service, "_require_colleagues", checked)
    await service.update(ctx, room.id, RoomUpdate(name="Open"))
    for _ in range(29):
        assert (await service.join(ctx, room.id)).my_role == "owner"
    with pytest.raises(RateLimitError):
        await service.join(ctx, room.id)
    assert checked.await_count == 29


async def test_only_real_room_changes_are_announced(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await _org(db, "ada", "grace", "linus")
    service = RoomService(db)
    ada, grace = org.ctx("ada"), org.ctx("grace")
    room = await service.create(ada, RoomCreate(name="Open"))
    announcements: list[uuid.UUID] = []

    def announce(changed: Conversation, *, previously_open: bool = False) -> None:
        announcements.append(changed.id)

    monkeypatch.setattr(service, "_announce", announce)
    for _ in range(2):
        joined = await service.join(grace, room.id)
        assert joined.my_role == "member"
    assert announcements == [room.id]
    for _ in range(2):
        await service.add_members(
            ada, room.id, RoomMembersAdd(user_ids=[org.id("grace"), org.id("linus")])
        )
    assert announcements == [room.id] * 2
    for _ in range(2):
        await service.update(ada, room.id, RoomUpdate(name="New name", description="Hello"))
    assert announcements == [room.id] * 3


async def test_joining_twice_at_once_answers_with_the_room_both_times(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A double click sends two joins; the second finds the row the first wrote
    only when it inserts, and must answer with the room, not a server error."""
    from app.repositories import conversation_member_repo

    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))
    await service.join(org.ctx("grace"), room.id)
    # The other request's check ran before this one's insert landed.
    monkeypatch.setattr(conversation_member_repo, "get", AsyncMock(return_value=None))

    again = await service.join(org.ctx("grace"), room.id)

    assert again.id == room.id
    assert await _members(db, room.id) == {org.id("ada"): "owner", org.id("grace"): "member"}


async def _three_in_a_room(factory: async_sessionmaker[AsyncSession]) -> tuple[_Org, uuid.UUID]:
    """Ada's open room, which Grace and then Linus joined, committed."""
    async with factory() as setup:
        org = await _org(setup, "boss", "ada", "grace", "linus")
        service = RoomService(setup)
        room = await service.create(org.ctx("ada"), RoomCreate(name="Open"))
        await service.join(org.ctx("grace"), room.id)
        await service.join(org.ctx("linus"), room.id)
        await setup.commit()
    return org, room.id


async def _at_once(
    factory: async_sessionmaker[AsyncSession],
    first: Callable[[RoomService], Awaitable[None]],
    second: Callable[[RoomService], Awaitable[None]],
) -> None:
    """Run `second` while `first` holds its changes uncommitted, then commit both."""
    held = factory()
    waiting: asyncio.Task[None] | None = None
    try:
        await first(RoomService(held))

        async def run_second() -> None:
            async with factory() as session:
                await second(RoomService(session))
                await session.commit()

        waiting = asyncio.create_task(run_second())
        await asyncio.sleep(0.4)
        assert not waiting.done()  # waiting for the lock the first writer holds

        await held.commit()
        await waiting
        waiting = None
    finally:
        if waiting is not None:
            waiting.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await waiting
        await held.close()


async def test_two_creators_cannot_take_the_last_organization_slot(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    org, _ = await _three_in_a_room(factory)
    monkeypatch.setattr(settings, "ROOMS_MAX_PER_ORGANIZATION", 2)

    async def create(service: RoomService) -> None:
        await service.create(org.ctx("grace"), RoomCreate(name="Second", visibility="private"))

    async def refused(service: RoomService) -> None:
        with pytest.raises(BadRequestError, match="creation limit"):
            await service.create(org.ctx("linus"), RoomCreate(name="Third"))

    await _at_once(factory, create, refused)


async def test_two_rooms_cannot_spend_the_same_remaining_bytes(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    org, one = await _three_in_a_room(factory)
    async with factory() as setup:
        other = await RoomService(setup).create(org.ctx("grace"), RoomCreate(name="Two"))
        await setup.commit()
    monkeypatch.setattr(settings, "ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION", 1025)
    post = RoomMessagePost(content="x")

    async def write(service: RoomService) -> None:
        await service.post_message(org.ctx("ada"), one, post)

    async def refused(service: RoomService) -> None:
        with pytest.raises(BadRequestError, match="storage limit"):
            await service.post_message(org.ctx("grace"), other.id, post)

    await _at_once(factory, write, refused)
    async with factory() as reading:
        charged = await reading.get(Conversation, one)
        uncharged = await reading.get(Conversation, other.id)
        assert charged is not None and charged.room_post_bytes == 1025
        assert uncharged is not None and uncharged.room_post_bytes == 0


async def test_the_owner_and_the_heir_leaving_at_once_still_leave_the_room_an_owner(
    engine: AsyncEngine,
) -> None:
    """The owner's leaving promotes whoever joined first while that person is
    leaving too. Each request read its own role before the other wrote, so the
    heir's request used to delete the newly promoted owner as a plain member and
    leave the third person in a room nobody may manage."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    org, room_id = await _three_in_a_room(factory)

    await _at_once(
        factory,
        lambda service: service.leave(org.ctx("ada"), room_id),
        lambda service: service.leave(org.ctx("grace"), room_id),
    )

    async with factory() as session:
        assert await _members(session, room_id) == {org.id("linus"): "owner"}


async def test_a_departing_owner_cannot_also_remove_their_successor(engine: AsyncEngine) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    org, room_id = await _three_in_a_room(factory)

    async def remove_heir(service: RoomService) -> None:
        with pytest.raises(AuthorizationError):
            await service.remove_member(org.ctx("ada"), room_id, org.id("grace"))

    await _at_once(factory, lambda service: service.leave(org.ctx("ada"), room_id), remove_heir)

    async with factory() as session:
        assert await _members(session, room_id) == {
            org.id("grace"): "owner",
            org.id("linus"): "member",
        }


async def test_leaving_as_the_owner_removes_you_answers_without_an_error(
    engine: AsyncEngine,
) -> None:
    """Once the owner's removal commits there is nobody left to take out, and
    the leaving answers as done rather than failing on a deleted row."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    org, room_id = await _three_in_a_room(factory)

    await _at_once(
        factory,
        lambda service: service.remove_member(org.ctx("ada"), room_id, org.id("grace")),
        lambda service: service.leave(org.ctx("grace"), room_id),
    )

    async with factory() as session:
        assert await _members(session, room_id) == {
            org.id("ada"): "owner",
            org.id("linus"): "member",
        }


async def test_joining_as_the_last_person_leaves_is_refused_once_the_room_is_archived(
    engine: AsyncEngine,
) -> None:
    """The last person's leaving archives the room while somebody joins it. The
    join used to read the room open before the archive landed and put a plain
    member in an archived room with no owner; under the room's lock it reads the
    archive and is refused."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as setup:
        org = await _org(setup, "boss", "ada", "grace")
        room = await RoomService(setup).create(org.ctx("ada"), RoomCreate(name="Open"))
        await setup.commit()

    joining: asyncio.Task[None] | None = None
    held = factory()
    try:
        await RoomService(held).leave(org.ctx("ada"), room.id)

        async def join() -> None:
            async with factory() as session:
                await RoomService(session).join(org.ctx("grace"), room.id)
                await session.commit()

        joining = asyncio.create_task(join())
        await asyncio.sleep(0.4)
        assert not joining.done()  # waiting for the leaving to commit

        await held.commit()
        with pytest.raises(NotFoundError):
            await joining
        joining = None
    finally:
        if joining is not None:
            joining.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await joining
        await held.close()

    async with factory() as session:
        assert await _members(session, room.id) == {}
        archived = await session.get(Conversation, room.id)
        assert archived is not None and archived.is_archived


@pytest.mark.parametrize("depart_first", [False, True])
async def test_no_invitation_survives_departure_from_the_organization(
    engine: AsyncEngine, depart_first: bool
) -> None:
    from app.services.member import end_membership

    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as setup:
        org = await _org(setup, "boss", "ada", "grace")
        room = await RoomService(setup).create(
            org.ctx("ada"), RoomCreate(name="Private", visibility="private")
        )
        await setup.commit()

    async def depart(service: RoomService) -> None:
        membership = await service.db.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == org.organization.id,
                OrganizationMember.user_id == org.id("grace"),
            )
        )
        assert membership is not None
        await end_membership(service.db, membership)

    async def invite(service: RoomService) -> None:
        additions = RoomMembersAdd(user_ids=[org.id("grace")])
        if depart_first:
            with pytest.raises(BadRequestError):
                await service.add_members(org.ctx("ada"), room.id, additions)
        else:
            await service.add_members(org.ctx("ada"), room.id, additions)

    if depart_first:
        await _at_once(factory, depart, invite)
    else:
        await _at_once(factory, invite, depart)
    async with factory() as session:
        assert await _members(session, room.id) == {org.id("ada"): "owner"}


async def test_deleting_the_organization_takes_its_rooms(db: AsyncSession) -> None:
    """Room rows hang off each other by restricting keys, so the order they go in matters."""
    world = await room_world(db)
    asked = await world.say("ada", "Shall we launch?")
    await world.say("grace", "Yes", reply_to=asked)
    room_id = world.room.id
    await db.commit()

    await OrganizationService(db).purge(world.organization)
    await db.commit()

    for model in (Conversation, Message):
        key = Conversation.id if model is Conversation else Message.conversation_id
        assert await db.scalar(select(func.count()).select_from(model).where(key == room_id)) == 0
