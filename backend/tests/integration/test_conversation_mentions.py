"""`@`-mentioning a teammate in a chat (#3746).

A mention is a note for the person named: they are told when they can open the
chat, the chat is shared with them first when its owner said so, and nobody
outside the organization can be named. Who cannot be reached is reported to the
author instead of failing a turn already written.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.models.conversation import Conversation
from app.db.models.conversation_share import ConversationShare
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.project import Project
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.repositories import conversation_share as conversation_share_repo
from app.schemas.mention import MentionRequest
from app.services.conversation_mentions import ConversationMentionService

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


async def _team(db: AsyncSession) -> tuple[Organization, User, User, User]:
    """An organization with the author, a teammate and a reader of the author's chat."""
    author, teammate, reader = (
        await _user(db, "Ada Author"),
        await _user(db, "Tom Teammate"),
        await _user(db, "Rita Reader"),
    )
    org = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=author.id
    )
    db.add(org)
    await db.flush()
    db.add_all(
        [
            OrganizationMember(organization_id=org.id, user_id=member.id)
            for member in (author, teammate, reader)
        ]
    )
    await db.flush()
    return org, author, teammate, reader


async def _chat(db: AsyncSession, org: Organization, owner: User, **extra: object) -> Conversation:
    chat = Conversation(user_id=owner.id, organization_id=org.id, title="Q4 offer", **extra)
    db.add(chat)
    await db.flush()
    return chat


def _ref(user: User, share: str | None = None) -> MentionRequest:
    return MentionRequest.model_validate({"kind": "member", "id": str(user.id), "share": share})


async def _mentions(db: AsyncSession, recipient: User) -> list[Notification]:
    rows = await db.execute(
        select(Notification).where(
            Notification.recipient_user_id == recipient.id,
            Notification.event_type == NotificationEventType.MENTIONED,
        )
    )
    return list(rows.scalars())


async def test_people_are_named_by_the_organization_and_outsiders_dropped(
    db: AsyncSession,
) -> None:
    org, _author, teammate, _reader = await _team(db)
    outsider = await _user(db, "Olga Outsider")

    people = await ConversationMentionService(db).people(
        org.id,
        [
            _ref(teammate),
            _ref(outsider),
            _ref(teammate),
            MentionRequest(kind="member", id="not-a-uuid"),
        ],
    )

    assert [(person.kind, person.id, person.name) for person in people] == [
        ("member", str(teammate.id), "Tom Teammate")
    ]


async def test_access_says_who_can_open_the_chat_and_that_its_owner_can_share(
    db: AsyncSession,
) -> None:
    org, author, teammate, reader = await _team(db)
    chat = await _chat(db, org, author)
    await conversation_share_repo.create(
        db, conversation_id=chat.id, shared_by=author.id, shared_with=reader.id, permission="view"
    )

    access = await ConversationMentionService(db).access(
        user_id=author.id,
        organization_id=org.id,
        conversation_id=chat.id,
        project_id=None,
        people=[teammate.id, reader.id, author.id],
    )

    assert {(item.user_id, item.can_open, item.can_share) for item in access} == {
        (teammate.id, False, True),
        (reader.id, True, False),
    }


async def test_a_reader_who_is_not_the_owner_cannot_offer_a_share(db: AsyncSession) -> None:
    org, author, teammate, reader = await _team(db)
    chat = await _chat(db, org, author)
    await conversation_share_repo.create(
        db, conversation_id=chat.id, shared_by=author.id, shared_with=reader.id, permission="edit"
    )

    [item] = await ConversationMentionService(db).access(
        user_id=reader.id,
        organization_id=org.id,
        conversation_id=chat.id,
        project_id=None,
        people=[teammate.id],
    )

    assert (item.can_open, item.can_share) == (False, False)


async def test_access_to_a_chat_the_caller_cannot_open_is_refused(db: AsyncSession) -> None:
    org, author, teammate, _reader = await _team(db)
    chat = await _chat(db, org, author)

    with pytest.raises(NotFoundError):
        await ConversationMentionService(db).access(
            user_id=teammate.id,
            organization_id=org.id,
            conversation_id=chat.id,
            project_id=None,
            people=[author.id],
        )


async def test_a_new_chat_is_the_authors_alone_and_a_projects_is_its_viewers(
    db: AsyncSession,
) -> None:
    org, author, teammate, _reader = await _team(db)
    project = Project(
        organization_id=org.id,
        owner_user_id=teammate.id,
        name="Launch",
        visibility=Visibility.ORG.value,
    )
    db.add(project)
    await db.flush()
    service = ConversationMentionService(db)

    [fresh] = await service.access(
        user_id=author.id,
        organization_id=org.id,
        conversation_id=None,
        project_id=None,
        people=[teammate.id],
    )
    [in_project] = await service.access(
        user_id=author.id,
        organization_id=org.id,
        conversation_id=None,
        project_id=project.id,
        people=[teammate.id],
    )

    assert (fresh.can_open, fresh.can_share) == (False, True)
    assert (in_project.can_open, in_project.can_share) == (True, False)


async def test_project_mention_access_requires_the_callers_own_project_access(
    db: AsyncSession,
) -> None:
    org, author, teammate, _reader = await _team(db)
    project = Project(organization_id=org.id, owner_user_id=teammate.id, name="Private launch")
    db.add(project)
    await db.flush()

    with pytest.raises(NotFoundError, match="Project not found"):
        await ConversationMentionService(db).access(
            user_id=author.id,
            organization_id=org.id,
            conversation_id=None,
            project_id=project.id,
            people=[teammate.id],
        )


async def test_a_mention_tells_a_reader_once_with_a_link_to_the_message(db: AsyncSession) -> None:
    org, author, _teammate, reader = await _team(db)
    chat = await _chat(db, org, author)
    await conversation_share_repo.create(
        db, conversation_id=chat.id, shared_by=author.id, shared_with=reader.id, permission="view"
    )
    message_id = uuid.uuid4()

    delivery = await ConversationMentionService(db).deliver(
        author=author,
        organization_id=org.id,
        conversation_id=chat.id,
        message_id=message_id,
        text="@Rita Reader can you check the numbers?",
        refs=[_ref(reader), _ref(reader), _ref(author)],
    )

    assert delivery.told == [reader.id]
    assert delivery.unreached == {}
    [notice] = await _mentions(db, reader)
    assert notice.context_url == f"/chat?id={chat.id}&message={message_id}&org={org.id}"
    assert notice.render_context is not None
    assert notice.render_context["mentioned_by"] == "Ada Author"
    assert notice.render_context["excerpt"].startswith("@Rita Reader can you")
    assert await _mentions(db, author) == []


@pytest.mark.parametrize("required, verified", [(False, False), (True, True), (True, False)])
async def test_the_owner_shares_the_chat_with_who_could_not_open_it_then_tells_them(
    db: AsyncSession, required: bool, verified: bool
) -> None:
    org, author, teammate, _reader = await _team(db)
    org.require_mfa = required
    chat = await _chat(db, org, author)

    delivery = await ConversationMentionService(db).deliver(
        author=author,
        organization_id=org.id,
        conversation_id=chat.id,
        message_id=uuid.uuid4(),
        text="@Tom Teammate over to you",
        refs=[_ref(teammate, share="edit")],
        mfa_verified=verified,
    )

    share = await conversation_share_repo.get_share(db, chat.id, teammate.id)
    if required and not verified:
        assert share is None
        assert delivery.told == []
        assert delivery.unreached == {teammate.id: "Tom Teammate"}
        assert await _mentions(db, teammate) == []
        return
    assert delivery.told == [teammate.id]
    assert isinstance(share, ConversationShare)
    assert share.permission == "edit"
    # One notice, about the message: the share is not announced separately.
    shared = await db.execute(
        select(Notification).where(
            Notification.recipient_user_id == teammate.id,
            Notification.event_type == NotificationEventType.RESOURCE_SHARED,
        )
    )
    assert list(shared.scalars()) == []
    assert len(await _mentions(db, teammate)) == 1


async def test_who_cannot_open_the_chat_and_was_not_shared_with_is_not_told(
    db: AsyncSession,
) -> None:
    org, author, teammate, reader = await _team(db)
    project = Project(organization_id=org.id, owner_user_id=author.id, name="Launch")
    db.add(project)
    await db.flush()
    in_project = await _chat(db, org, author, project_id=project.id)
    service = ConversationMentionService(db)

    unshared = await service.deliver(
        author=author,
        organization_id=org.id,
        conversation_id=(await _chat(db, org, author)).id,
        message_id=uuid.uuid4(),
        text="@Tom Teammate",
        refs=[_ref(teammate)],
    )
    # A project's chat is read through its project: a share is refused.
    project_chat = await service.deliver(
        author=author,
        organization_id=org.id,
        conversation_id=in_project.id,
        message_id=uuid.uuid4(),
        text="@Rita Reader",
        refs=[_ref(reader, share="view")],
    )

    assert (unshared.told, unshared.unreached) == ([], {teammate.id: "Tom Teammate"})
    assert (project_chat.told, project_chat.unreached) == ([], {reader.id: "Rita Reader"})
    assert await _mentions(db, teammate) == []
    assert await _mentions(db, reader) == []
    assert await conversation_share_repo.get_share(db, in_project.id, reader.id) is None
