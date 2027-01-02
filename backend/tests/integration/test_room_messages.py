"""People talking in a room, against real rows (#3902, stage 2).

A room's message is a person's words, stored with them as its author and
answered by nobody: no run, no agent, no model. Who may post is who may read,
the room's members, and the refusals answer as missing for everybody else, as
every other room call does.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.v1.rooms import preview_room_link, remove_room_message, upload_room_file
from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.db.models.conversation import Conversation, Message
from app.db.models.notification import Notification
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import conversation_member as conversation_member_repo
from app.repositories import conversation_repo, room_repo
from app.schemas.conversation import MessageRead
from app.schemas.mention import Mentionable, MentionRequest
from app.schemas.room import RoomCreate, RoomLink, RoomLinkPreview, RoomMessagePost, RoomUpdate
from app.services.agent import persist_user_turn
from app.services.agent_session import AgentSession
from app.services.attachments import load_turn_attachments
from app.services.authz.types import Credential, Execution, Principal
from app.services.conversation import ConversationService
from app.services.conversation_mentions import ConversationMentionService
from app.services.file_storage import get_file_storage
from app.services.file_upload import FileUploadService
from app.services.message_reaction import MessageReactionService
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


async def test_whoever_starts_listening_is_told_the_rooms_newest_message(db: AsyncSession) -> None:
    org = await _org(db, "ada")
    service, ada = RoomService(db), org.ctx("ada")
    room = await service.create(ada, RoomCreate(name="Open"))
    chat = Conversation(organization_id=org.organization.id, user_id=org.id("ada"))
    db.add(chat)
    await db.flush()
    await service.post_message(ada, room.id, RoomMessagePost(content="Ready"))
    last, _ = await service.post_message(ada, room.id, RoomMessagePost(content="Steady"))

    @asynccontextmanager
    async def current_db() -> AsyncIterator[AsyncSession]:
        yield db

    async def events(_: str) -> AsyncIterator[dict[str, object]]:
        yield {"type": "listening"}

    socket = MagicMock(send_json=AsyncMock())
    session = AgentSession(socket, org.people["ada"], org.organization)
    with (
        patch("app.services.agent_session.get_db_context", current_db),
        patch("app.services.agent_session.chat_room.events", events),
        patch.object(session, "_still_reads", AsyncMock(return_value=True)),
        patch.object(session, "_send_presence", AsyncMock()),
    ):
        await session._hear_room(str(room.id))
        # A person's own chat hears its turns, which a read already covers.
        await session._hear_room(str(chat.id))
    [said] = [call.args[0] for call in socket.send_json.await_args_list]
    assert said["type"] == "room_listening"
    assert said["data"] == {"conversation_id": str(room.id), "message_id": str(last.id)}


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

    messages, _, _, _requires_rooms = await ConversationService(db).transcript(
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


async def test_room_uploads_follow_the_post_and_current_membership(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace", "linus")
    ada, grace, outsider = (org.ctx(n) for n in ("ada", "grace", "linus"))
    service = RoomService(db)
    room = await service.create(ada, RoomCreate(name="Launch", member_ids=[grace.subject_id]))
    files = FileUploadService(db)
    with pytest.raises(NotFoundError):
        await service.upload_file(outsider, room.id, "x.txt", "text/plain", b"x")
    for name, data in [("../x", b"text"), ("x.txt", b""), ("clip.webm", b"not a video")]:
        with pytest.raises(BadRequestError):
            await service.upload_file(ada, room.id, name, None, data)
    with patch.object(get_file_storage(), "save", AsyncMock(return_value="test/room")):
        note = await upload_room_file(
            room.id, UploadFile(BytesIO(b"Launch"), filename="launch.txt"), service, ada
        )
        clip = await service.upload_file(ada, room.id, "clip.mp4", "video/mp4", b"0000ftypmoovmdat")
    assert clip.mime_type == "video/mp4"
    with pytest.raises(NotFoundError):
        await files.get_readable_file(clip.id, user_id=grace.subject_id)
    with pytest.raises(NotFoundError):
        await ConversationService(db).room_uploads(
            [str(note.id)], user_id=ada.subject_id, organization_id=uuid.uuid4()
        )
    with pytest.raises(BadRequestError):
        await ConversationService(db).room_uploads(
            [str(note.id)] * 2, user_id=ada.subject_id, organization_id=ada.organization_id
        )
    for file_ids in [[clip.id] * 2, [uuid.uuid4() for _ in range(21)]]:
        with pytest.raises(ValidationError):
            RoomMessagePost(content="", file_ids=file_ids)
    post = RoomMessagePost(content="", file_ids=[clip.id, note.id], client_message_id="files")
    with pytest.raises(BadRequestError):
        await service.post_message(grace, room.id, post)
    sent, inserted = await service.post_message(ada, room.id, post)
    assert inserted and {file.id for file in sent.files} == {note.id, clip.id}
    assert sent.content == "" and sent.run_id is None
    again, inserted = await service.post_message(ada, room.id, post)
    assert not inserted and again.id == sent.id
    with pytest.raises(BadRequestError):
        await service.post_message(ada, room.id, post.model_copy(update={"file_ids": [note.id]}))
    assert (await files.get_readable_file(clip.id, user_id=grace.subject_id)).id == clip.id
    await service.leave(grace, room.id)
    with pytest.raises(NotFoundError):
        await files.get_readable_file(clip.id, user_id=grace.subject_id)


async def test_live_replies_respect_each_reader_even_when_the_root_is_on_an_older_page(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace")
    owner, member = org.ctx("ada"), org.ctx("grace")
    service = RoomService(db)
    room = await service.create(owner, RoomCreate(name="Drafts", member_ids=[member.subject_id]))
    root, _ = await service.post_message(owner, room.id, RoomMessagePost(content="Old quote"))
    await service.remove_message(member, room.id, root.id, everyone=False)
    reply, _ = await service.post_message(
        owner, room.id, RoomMessagePost(content="New reply", reply_to_message_id=root.id)
    )
    shared = reply.model_dump(mode="json")
    prompt = {
        "conversation_id": str(room.id),
        "message_id": str(root.id),
        "in_room": True,
        "content": root.content,
        "files": [{"filename": "old.pdf"}],
        "mentions": [{"name": "Ada"}],
    }

    @asynccontextmanager
    async def current_db() -> AsyncIterator[AsyncSession]:
        yield db

    async def events(_: str) -> AsyncIterator[dict[str, object]]:
        yield {"type": "message", "message": shared, "socket": "author"}

    for name in ("grace", "ada"):
        socket = MagicMock(send_json=AsyncMock())
        session = AgentSession(socket, org.people[name], org.organization)
        with (
            patch("app.services.agent_session.get_db_context", current_db),
            patch("app.services.agent_session.chat_room.events", events),
            patch.object(session, "_still_reads", AsyncMock(return_value=True)),
            patch.object(session, "_send_presence", AsyncMock()),
        ):
            await session._hear_room(str(room.id))
            await session._send_chat_frame("turn_prompt", prompt)
            await session._send_chat_frame("turn_passed", {"reply_to": shared["reply_to"]})
            await session._send_chat_frame("background_task_turn", {"reply_to": shared["reply_to"]})
        message, question, passed, resumed = [
            call.args[0]["data"] for call in socket.send_json.await_args_list
        ]
        for data in (message["message"], passed, resumed):
            assert data["reply_to"]["message_id"] == str(root.id)
            assert data["reply_to"]["excerpt"] == (root.content if name == "ada" else "")
        if name == "grace":
            assert question["room_removed"] and not question["content"]
            assert not question.get("files") and not question.get("mentions")
        else:
            assert question == prompt and question["content"] == "Old quote"
            assert question["files"] and question["mentions"]

    await service.remove_message(owner, room.id, root.id, everyone=True)
    with patch("app.services.agent_session.get_db_context", current_db):
        await session._send_chat_frame("turn_prompt", prompt)
    assert socket.send_json.await_args.args[0]["data"]["room_removed"]


async def test_live_replay_never_returns_a_passage_a_moderator_permanently_deleted(
    db: AsyncSession,
) -> None:
    """A permanent delete removes the row. The saved live trace still names that
    id, so a member who joins the running reply must not receive the passage."""
    org = await _org(db, "ada", "grace")
    owner, member = org.ctx("ada"), org.ctx("grace")
    service = RoomService(db)
    room = await service.create(owner, RoomCreate(name="Drafts", member_ids=[member.subject_id]))
    quoted, _ = await service.post_message(
        owner, room.id, RoomMessagePost(content="Ship the confidential Friday plan")
    )
    reply, _ = await service.post_message(
        member,
        room.id,
        RoomMessagePost(
            content="Change Friday",
            reply_to_message_id=quoted.id,
            quoted_excerpt="confidential Friday plan",
        ),
    )
    prompt = {
        "conversation_id": str(room.id),
        "message_id": str(reply.id),
        "in_room": True,
        "content": reply.content,
        "reply_to": {
            "message_id": str(quoted.id),
            "role": "user",
            "excerpt": "confidential Friday plan",
            "passage": True,
        },
    }

    @asynccontextmanager
    async def current_db() -> AsyncIterator[AsyncSession]:
        yield db

    quoted_row = await db.get(Message, quoted.id)
    assert quoted_row is not None
    await conversation_repo.remove_message_from_history(db, quoted_row)

    socket = MagicMock(send_json=AsyncMock())
    session = AgentSession(socket, org.people["grace"], org.organization)
    with patch("app.services.agent_session.get_db_context", current_db):
        await session._send_chat_frame("turn_prompt", prompt)
    shown = socket.send_json.await_args.args[0]["data"]
    assert shown["reply_to"]["excerpt"] == ""
    assert "confidential Friday plan" not in str(shown)


async def test_removal_preserves_threads_and_never_grants_moderation_to_a_member(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace", "linus")
    owner, author, member = (org.ctx(n) for n in ("ada", "grace", "linus"))
    service = RoomService(db)
    room = await service.create(
        owner, RoomCreate(name="Release", member_ids=[author.subject_id, member.subject_id])
    )
    other = await service.create(owner, RoomCreate(name="Other"))
    text = "Confidential draft"
    with patch.object(get_file_storage(), "save", AsyncMock(return_value="test/room")):
        upload = await service.upload_file(author, room.id, "draft.txt", "text/plain", b"draft")
    post = RoomMessagePost(content=text, file_ids=[upload.id], client_message_id="draft")
    root, _ = await service.post_message(author, room.id, post)
    answer, _ = await service.post_message(
        member,
        room.id,
        RoomMessagePost(content="reply", reply_to_message_id=root.id, quoted_excerpt="draft"),
    )
    reactions = MessageReactionService(db)

    async def react() -> None:
        await reactions.react(
            conversation_id=room.id,
            message_id=root.id,
            user_id=owner.subject_id,
            organization_id=owner.organization_id,
            emoji="👍",
            ctx=owner,
        )

    await react()
    await reactions.unreact(
        conversation_id=room.id,
        message_id=root.id,
        user_id=owner.subject_id,
        organization_id=owner.organization_id,
        emoji="👍",
        ctx=owner,
    )
    await react()
    with pytest.raises(AuthorizationError):
        await service.remove_message(member, room.id, root.id, everyone=True)
    with pytest.raises(NotFoundError):
        await service.remove_message(owner, other.id, root.id, everyone=True)
    await remove_room_message(room.id, root.id, service, member)
    await service.remove_message(member, room.id, root.id, everyone=False)

    async def read(ctx: Principal) -> list[MessageRead]:
        rows, _, _, _requires_rooms = await ConversationService(db).transcript(
            room.id,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            ctx=ctx,
            include_tool_calls=True,
        )
        return [MessageRead.model_validate(row) for row in rows]

    hidden, reply = await read(member)
    assert hidden.room_removed and not hidden.content and not hidden.files and not hidden.reactions
    assert reply.reply_to and reply.reply_to.message_id == root.id and not reply.reply_to.excerpt
    visible, reply = await read(owner)
    assert visible.content == text and visible.files and visible.reactions[0].mine
    assert reply.reply_to and reply.reply_to.passage and reply.reply_to.excerpt == "draft"
    row = await db.get(Message, answer.id)
    room_row = await db.get(Conversation, room.id)
    assert row is not None and room_row is not None
    assert "draft" in await ConversationService(db).model_text(row, room_row)
    assert room_row.room_post_bytes == 3 * 1024 + upload.size + len("draft") + len(
        text.encode()
    ) + len("replydraft")
    # The replacement is allowed to include the original quote.
    row.model_content = "Screened reply about draft"
    await db.flush()
    await service.remove_message(author, room.id, root.id, everyone=True)
    await service.remove_message(author, room.id, root.id, everyone=True)
    removed, reply = await read(owner)
    assert (
        removed.room_removed and not removed.content and not removed.files and not removed.reactions
    )
    assert reply.content == "reply" and reply.reply_to and not reply.reply_to.excerpt
    await db.refresh(row)
    assert row.quoted_excerpt is None
    assert "draft" not in await ConversationService(db).model_text(row, room_row)
    with pytest.raises(NotFoundError):
        await react()
    with pytest.raises(NotFoundError):
        await FileUploadService(db).get_readable_file(upload.id, user_id=author.subject_id)
    with pytest.raises(BadRequestError):
        await service.post_message(author, room.id, post)
    await service.remove_message(owner, room.id, answer.id, everyone=True)
    assert all(row.room_removed for row in await read(author))
    await service.leave(member, room.id)
    with pytest.raises(NotFoundError):
        await service.remove_message(member, room.id, answer.id, everyone=False)


async def test_a_preview_is_only_available_to_a_member(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    owner, other = org.ctx("ada"), org.ctx("grace")
    service = RoomService(db)
    room = await service.create(owner, RoomCreate(name="Preview", visibility="open"))
    data = RoomLink(url="https://example.org")
    with patch(
        "app.services.room_link.read_preview",
        AsyncMock(return_value=RoomLinkPreview(title="Example")),
    ) as read:
        with pytest.raises(NotFoundError):
            await preview_room_link(room.id, data, service, other)
        read.assert_not_awaited()
        assert (await preview_room_link(room.id, data, service, owner)).title == "Example"
        read.assert_awaited_once_with(data.url)


async def test_an_explicit_agent_turn_attaches_only_its_own_upload(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    speaker = org.ctx("ada")
    service = RoomService(db)
    room = await service.create(speaker, RoomCreate(name="Drafts", member_ids=[org.id("grace")]))
    with patch.object(get_file_storage(), "save", AsyncMock(return_value="test/room")):
        upload = await service.upload_file(speaker, room.id, "notes.txt", "text/plain", b"OK")

    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        yield db

    with patch("app.services.agent.get_db_context", session):
        prompt = await persist_user_turn(
            org.people["ada"],
            "@Support summarize",
            [str(upload.id)],
            str(room.id),
            None,
            speaker.organization_id,
            mentions=[Mentionable(kind="participant", id="support", name="Support")],
        )
    assert [file.id for file in prompt.room_files] == [upload.id]
    assert [mention.name for mention in prompt.room_mentions] == ["Support"]
    assert prompt.message_id is not None
    attached = await load_turn_attachments(
        db, prompt.message_id, [str(upload.id)], user_id=speaker.subject_id
    )
    assert [row.id for row in attached] == [upload.id]
    assert (
        await FileUploadService(db).get_readable_file(upload.id, user_id=org.id("grace"))
    ).message_id == prompt.message_id


async def test_a_question_to_an_agent_counts_towards_the_rooms_storage(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await _org(db, "ada")
    speaker = org.ctx("ada")
    room = await RoomService(db).create(speaker, RoomCreate(name="Drafts"))
    row = await db.get(Conversation, room.id)
    assert row is not None

    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        yield db

    quoted = "Żółw"
    source, _ = await RoomService(db).post_message(
        speaker, room.id, RoomMessagePost(content=quoted)
    )

    async def ask() -> None:
        with patch("app.services.agent.get_db_context", session):
            await persist_user_turn(
                org.people["ada"],
                "@Support go",
                [],
                str(room.id),
                None,
                speaker.organization_id,
                reply_to=str(source.id),
                quoted_excerpt=quoted,
            )

    await ask()
    assert row.room_post_bytes == 2 * (1024 + len(quoted.encode())) + len("@Support go")
    monkeypatch.setattr(settings, "ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION", row.room_post_bytes)
    with pytest.raises(BadRequestError, match="storage limit"):
        await ask()
    with pytest.raises(NotFoundError):
        await RoomService(db).charge_prompt(
            uuid.uuid4(), room.id, content="x", files=[], client_id=None, mentions=[]
        )
    with pytest.raises(NotFoundError):
        await RoomService(db).charge_prompt(
            org.organization.id, uuid.uuid4(), content="x", files=[], client_id=None, mentions=[]
        )


async def test_taking_a_message_back_takes_back_what_told_people_of_it(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Release", member_ids=[org.id("grace")])
    )
    named = [Mentionable(kind="member", id=str(org.id("grace")), name="grace")]
    kept, taken = [
        (
            await service.post_message(
                org.ctx("ada"), room.id, RoomMessagePost(content=words), mentions=named
            )
        )[0]
        for words in ("Hello @grace", "The price is 40 @grace")
    ]
    for said in (kept, taken):
        await ConversationMentionService(db).deliver(
            author=org.people["ada"],
            organization_id=org.organization.id,
            conversation_id=room.id,
            message_id=said.id,
            text=said.content,
            refs=[MentionRequest(kind="member", id=str(org.id("grace")))],
        )
    await service.remove_message(org.ctx("ada"), room.id, taken.id, everyone=True)
    assert list(await db.scalars(select(Notification.occurrence_id))) == [
        f"message:{kept.id}:{org.id('grace')}"
    ]


async def test_a_message_dated_before_the_reader_came_is_still_unread(db: AsyncSession) -> None:
    """Its writer committed after the reader had looked, so they never saw it."""
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Release", member_ids=[org.id("grace")])
    )
    await service.post_message(org.ctx("ada"), room.id, RoomMessagePost(content="Seen"))
    await conversation_repo.mark_read(db, user_id=org.id("grace"), conversation_id=room.id)
    late, _ = await service.post_message(
        org.ctx("ada"), room.id, RoomMessagePost(content="Written meanwhile")
    )
    await db.execute(
        update(Message)
        .where(Message.id == late.id)
        .values(created_at=Message.created_at - timedelta(minutes=1))
    )
    unread = await room_repo.news(db, room_ids=[room.id], user_id=org.id("grace"))
    assert unread == {room.id: (1, False)}
    message = await conversation_repo.get_message_by_id(db, late.id)
    assert message is not None
    assert await conversation_member_repo.untold(db, message) == [org.id("grace")]


async def test_a_message_taken_back_first_tells_nobody_they_were_named(db: AsyncSession) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Release", member_ids=[org.id("grace")])
    )
    said, _ = await service.post_message(
        org.ctx("ada"), room.id, RoomMessagePost(content="The price is 40 @grace")
    )
    assert await service.remove_message(org.ctx("ada"), room.id, said.id, everyone=True) == [
        said.id
    ]
    told = await ConversationMentionService(db).deliver(
        author=org.people["ada"],
        organization_id=org.organization.id,
        conversation_id=room.id,
        message_id=said.id,
        text=said.content,
        refs=[MentionRequest(kind="member", id=str(org.id("grace")))],
    )
    assert told.told == []
    assert await db.scalar(select(Notification.id)) is None


async def test_deleting_a_quoted_reply_clears_the_surviving_quote(db: AsyncSession) -> None:
    """A moderator delete SET NULLs `quoted_message_id` and would otherwise leave
    the excerpt. The surviving reply would then show the removed words as a quote
    of the thread root and replay them to the model."""
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Release", member_ids=[org.id("grace")])
    )
    root, _ = await service.post_message(
        org.ctx("ada"), room.id, RoomMessagePost(content="Ship it on Friday?")
    )
    quoted, _ = await service.post_message(
        org.ctx("grace"),
        room.id,
        RoomMessagePost(
            content="About Friday", reply_to_message_id=root.id, quoted_excerpt="Friday"
        ),
    )
    surviving, _ = await service.post_message(
        org.ctx("ada"),
        room.id,
        RoomMessagePost(
            content="Please change it",
            reply_to_message_id=quoted.id,
            quoted_excerpt="About Friday",
        ),
    )
    row = await db.get(Message, surviving.id)
    quoted_row = await db.get(Message, quoted.id)
    assert row is not None and quoted_row is not None
    assert row.quoted_message_id == quoted.id and row.quoted_excerpt == "About Friday"
    row.model_content = "In reply to grace:\nAbout Friday\n\nPlease change it"
    await db.flush()

    await conversation_repo.remove_message_from_history(db, quoted_row)

    await db.refresh(row)
    assert row.quoted_message_id is None
    assert row.quoted_excerpt is None
    assert row.model_content == ""
    room_row = await db.get(Conversation, room.id)
    assert room_row is not None
    said = await ConversationService(db).model_text(row, room_row)
    assert "About Friday" not in said
    shown, _, _, _ = await ConversationService(db).transcript(
        room.id,
        organization_id=org.ctx("ada").organization_id,
        user_id=org.id("ada"),
        ctx=org.ctx("ada"),
        include_tool_calls=True,
    )
    reply = next(item for item in shown if item.id == surviving.id)
    quote = MessageRead.model_validate(reply).reply_to
    nested = quote.quoted if quote is not None else None
    assert nested is None or nested.excerpt != "About Friday"
    assert quote is None or quote.excerpt != "About Friday"


async def test_a_message_written_while_the_read_was_on_its_way_stays_unread(
    db: AsyncSession,
) -> None:
    org = await _org(db, "ada", "grace")
    service = RoomService(db)
    room = await service.create(
        org.ctx("ada"), RoomCreate(name="Release", member_ids=[org.id("grace")])
    )
    seen, _ = await service.post_message(org.ctx("ada"), room.id, RoomMessagePost(content="Seen"))
    await service.post_message(org.ctx("ada"), room.id, RoomMessagePost(content="Just after"))
    await conversation_repo.mark_read(
        db, user_id=org.id("grace"), conversation_id=room.id, through=[seen.id]
    )
    assert await room_repo.news(db, room_ids=[room.id], user_id=org.id("grace")) == {
        room.id: (1, False)
    }
