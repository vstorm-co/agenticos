"""People talking in a room, against real rows (#3902, stage 2).

A room's message is a person's words, stored with them as its author and
answered by nobody: no run, no agent, no model. Who may post is who may read,
the room's members, and the refusals answer as missing for everybody else, as
every other room call does.
"""

import uuid
from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.conversation import Conversation, Message
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.schemas.mention import Mentionable
from app.schemas.room import RoomCreate, RoomMessagePost, RoomUpdate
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


async def _stored(db: AsyncSession, room_id: uuid.UUID) -> list[Message]:
    rows = await db.execute(
        select(Message).where(Message.conversation_id == room_id).order_by(Message.ordinal)
    )
    return list(rows.scalars())


async def test_a_members_message_is_theirs_and_starts_nothing(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"),
        RoomCreate(name="Launch", visibility="private", member_ids=[org.id("grace")]),
    )

    posted, _ = await service.post_message(
        org.ctx("grace"),
        room.id,
        RoomMessagePost(content="  Ship it on Friday?  ", client_message_id="tab-1"),
    )

    assert posted.content == "Ship it on Friday?"
    assert posted.client_message_id == "tab-1"
    assert posted.sender is not None
    assert (posted.sender.user_id, posted.sender.name) == (org.id("grace"), "grace")
    (stored,) = await _stored(db, room.id)
    assert (stored.role, stored.author_user_id) == ("user", org.id("grace"))
    # A person's words, answered by nobody.
    assert (stored.agent_id, stored.run_id, stored.model_name) == (None, None, None)


async def test_reconnect_returns_the_same_message_only_for_this_writer_in_this_room(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    ada, grace = org.ctx("ada"), org.ctx("grace")
    room = await service.create(ada, RoomCreate(name="Open", member_ids=[org.id("grace")]))
    other = await service.create(ada, RoomCreate(name="Other"))
    text = RoomMessagePost(content="Ready", client_message_id="local-1")
    first, inserted = await service.post_message(ada, room.id, text)
    assert inserted
    again, inserted = await service.post_message(ada, room.id, text)
    assert not inserted and again.id == first.id
    with pytest.raises(BadRequestError):
        await service.post_message(
            ada, room.id, RoomMessagePost(content="Changed", client_message_id="local-1")
        )
    assert (await service.post_message(grace, room.id, text))[1]
    assert (await service.post_message(ada, other.id, text))[1]
    assert len(await _stored(db, room.id)) == 2


@pytest.mark.security
async def test_post_quota_is_shared_across_rooms_and_charged_once_until_deletion(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await _org(db, "ada")
    ctx = org.ctx("ada")
    service = RoomService(db)
    one = await service.create(ctx, RoomCreate(name="One"))
    two = await service.create(ctx, RoomCreate(name="Two"))
    post = RoomMessagePost(content="Żółw", client_message_id="a")
    charge = 1024 + len(post.content.encode()) + 1
    monkeypatch.setattr(settings, "ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION", charge)
    saved, inserted = await service.post_message(ctx, one.id, post)
    assert inserted
    repeated, inserted = await service.post_message(ctx, one.id, post)
    assert not inserted and repeated.id == saved.id
    row = await db.get(Conversation, one.id)
    assert row is not None and row.room_post_bytes == charge
    with pytest.raises(BadRequestError, match="storage limit"):
        await service.post_message(ctx, two.id, post)
    assert await _stored(db, two.id) == []
    other = await _org(db, "grace")
    other_room = await service.create(other.ctx("grace"), RoomCreate(name="Other"))
    await service.post_message(other.ctx("grace"), other_room.id, post)
    await db.delete(row)
    await db.flush()
    with pytest.raises(BadRequestError, match="storage limit"):
        await service.post_message(
            ctx,
            two.id,
            post,
            mentions=[Mentionable(kind="member", id=str(ctx.subject_id), name="Ada")],
        )
    _, inserted = await service.post_message(ctx, two.id, post)
    assert inserted


async def test_somebody_outside_the_room_cannot_post_in_it(db: AsyncSession) -> None:
    """An open room is joined before it is written in, like it is read; and a
    private one answers as missing, so a refusal does not say it exists."""
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    opened = await service.create(org.ctx("ada"), RoomCreate(name="Lunch", visibility="open"))
    private = await service.create(org.ctx("ada"), RoomCreate(name="Board", visibility="private"))

    for room in (opened, private):
        with pytest.raises(NotFoundError):
            await service.post_message(org.ctx("grace"), room.id, RoomMessagePost(content="Hello?"))
        assert await _stored(db, room.id) == []


async def test_a_room_in_another_organization_answers_as_missing(db: AsyncSession) -> None:
    acme = await _org(db, "ada")
    globex = await _org(db, "linus")
    service = RoomService(db)
    room = await service.create(acme.ctx("ada"), RoomCreate(name="Launch", visibility="open"))

    with pytest.raises(NotFoundError):
        await service.post_message(globex.ctx("linus"), room.id, RoomMessagePost(content="Hi"))


async def test_an_archived_room_takes_no_new_message(db: AsyncSession) -> None:
    """Archiving says the room is finished; a message would silently reopen it."""
    org = await _org(db, "ada")
    service = RoomService(db)
    room = await service.create(org.ctx("ada"), RoomCreate(name="Launch", visibility="open"))
    await service.update(org.ctx("ada"), room.id, RoomUpdate(is_archived=True))

    with pytest.raises(BadRequestError):
        await service.post_message(org.ctx("ada"), room.id, RoomMessagePost(content="Still here?"))
    assert await _stored(db, room.id) == []


async def test_a_reply_answers_a_message_in_the_same_room(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    launch = await service.create(
        org.ctx("ada"), RoomCreate(name="Launch", visibility="open", member_ids=[org.id("grace")])
    )
    board = await service.create(org.ctx("ada"), RoomCreate(name="Board", visibility="private"))
    asked, _ = await service.post_message(
        org.ctx("ada"), launch.id, RoomMessagePost(content="Friday?")
    )
    elsewhere, _ = await service.post_message(
        org.ctx("ada"), board.id, RoomMessagePost(content="Budget")
    )

    answer, _ = await service.post_message(
        org.ctx("grace"),
        launch.id,
        RoomMessagePost(content="Friday works", reply_to_message_id=asked.id),
    )
    assert answer.reply_to is not None
    assert answer.reply_to.message_id == asked.id

    with pytest.raises(BadRequestError):
        await service.post_message(
            org.ctx("grace"),
            launch.id,
            RoomMessagePost(content="Sure", reply_to_message_id=elsewhere.id),
        )


async def test_the_people_a_message_names_are_kept_on_it(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Launch", visibility="open", member_ids=[org.id("grace")])
    )

    posted, _ = await service.post_message(
        org.ctx("ada"),
        room.id,
        RoomMessagePost(content="@grace can you check?"),
        mentions=[Mentionable(kind="member", id=str(org.id("grace")), name="grace")],
    )

    assert posted.parts is not None
    (mention,) = posted.parts
    assert (mention.type, mention.mention_kind, mention.mention_id, mention.text) == (
        "mention",
        "member",
        str(org.id("grace")),
        "grace",
    )


def test_a_message_says_something_and_stays_a_message() -> None:
    """Blank says nothing, and a room's message reaches every member's screen,
    so one the size of a document is refused rather than broadcast."""
    with pytest.raises(ValidationError):
        RoomMessagePost(content="   ")
    with pytest.raises(ValidationError):
        RoomMessagePost(content="x" * 20_001)
    assert RoomMessagePost(content="x" * 20_000).content == "x" * 20_000


async def test_a_message_whose_writer_has_gone_says_so(db: AsyncSession) -> None:
    """A room has no owner whose turns these could be, so an author whose account
    was deleted reads as gone - never as the reader's own "You"."""
    from app.services.conversation import ConversationService

    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Launch", visibility="open", member_ids=[org.id("grace")])
    )
    await service.post_message(org.ctx("grace"), room.id, RoomMessagePost(content="Bye all"))
    organization_id, reader = org.organization.id, org.id("ada")
    await db.delete(org.people["grace"])
    await db.flush()
    # Read afresh, as the next request would: the rows in this session still
    # carry the author the database has since set to null.
    db.expunge_all()

    messages, _, _ = await ConversationService(db).transcript(
        room.id, organization_id=organization_id, user_id=reader, include_tool_calls=True
    )

    (message,) = messages
    assert getattr(message, "sender", None) is None
    assert getattr(message, "sender_gone", False) is True


async def test_a_member_sees_how_many_messages_they_have_not_read_and_if_one_names_them(
    db: AsyncSession,
) -> None:
    """Their own messages are never news to them, and opening the room resets
    both; somebody who has not joined an open room reads none of it."""
    from app.repositories import conversation_repo

    org = await _org(db, "ada", "grace", "linus")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Launch", visibility="open", member_ids=[org.id("grace")])
    )

    async def state(name: str) -> tuple[int, bool]:
        (listed,) = [r for r in (await service.list_rooms(org.ctx(name))).items if r.id == room.id]
        return listed.unread_count, listed.mentioned

    assert await state("grace") == (0, False)
    await service.post_message(org.ctx("ada"), room.id, RoomMessagePost(content="Friday?"))
    await service.post_message(org.ctx("grace"), room.id, RoomMessagePost(content="Maybe"))
    await service.post_message(
        org.ctx("ada"),
        room.id,
        RoomMessagePost(content="@grace sure?"),
        mentions=[Mentionable(kind="member", id=str(org.id("grace")), name="grace")],
    )

    assert await state("grace") == (2, True)
    assert await state("ada") == (1, False)
    assert await state("linus") == (0, False)

    await conversation_repo.mark_read(db, user_id=org.id("grace"), conversation_id=room.id)
    assert await state("grace") == (0, False)

    later, _ = await service.post_message(
        org.ctx("ada"), room.id, RoomMessagePost(content="Hello?")
    )
    # Every write here shares one transaction and so one `now()`; a message from
    # a later request is stamped later than the read.
    await db.execute(
        update(Message)
        .where(Message.id == later.id)
        .values(created_at=func.now() + timedelta(seconds=1))
    )
    assert await state("grace") == (1, False)
