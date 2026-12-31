"""A conversation belongs to one organization, and the service enforces it.

`ConversationService._resolve` used to skip the tenant predicate whenever
`organization_id` was `None`, and `None` was the default. Two routes serving
ordinary members omitted it, so any signed-in user who knew a UUID could read a
full transcript from another organization - tool calls and their arguments
included - and append a turn to it, `role: "assistant"` included, which then
rendered to its owner as the agent's own words.

The suite did not catch it. `tests/api/test_conversation_scoping.py` asserted
that the route passed `user_id` to a `MagicMock` service, and it did; `user_id`
enriches messages with ratings and authorizes nothing. The assertion held while
the behaviour it stood for did not - the "no test for a mock" case
`.claude/rules/testing.md` names.

So these run against a real `ConversationService` and a real database, and
assert the consequence: the row is reported missing, and nothing is written.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime

import pytest
from pydantic_ai.messages import ModelRequest, UserPromptPart
from sqlalchemy import inspect
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import conversation as conversation_repo
from app.repositories import conversation_share as conversation_share_repo
from app.schemas.conversation import HistoryCheckpoint, HistoryProvenance, MessageCreate
from app.services.conversation import ConversationService
from app.services.conversation_share import ConversationShareService

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _member(db) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _org(db, *, name: str) -> Organization:
    founder = await _member(db)
    organization = Organization(
        id=uuid.uuid4(),
        name=name,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        created_by_user_id=founder.id,
    )
    db.add(organization)
    await db.flush()
    return organization


async def _membership(db, organization: Organization, user: User) -> None:
    db.add(OrganizationMember(id=uuid.uuid4(), organization_id=organization.id, user_id=user.id))
    await db.flush()


async def _conversation(db, organization: Organization, owner: User) -> Conversation:
    conversation = Conversation(
        id=uuid.uuid4(),
        user_id=owner.id,
        organization_id=organization.id,
        title="Quarterly numbers",
    )
    db.add(conversation)
    await db.flush()
    # Added to the session rather than appended to `conversation.messages`,
    # which would lazy-load the relationship outside the greenlet.
    db.add(Message(id=uuid.uuid4(), conversation_id=conversation.id, role="user", content="secret"))
    await db.flush()
    return conversation


@pytest.mark.parametrize("include_messages", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
async def test_normal_reads_leave_model_summary_unloaded_but_the_run_can_read_it(
    db: AsyncSession, include_messages: bool, legacy: bool
) -> None:
    organization = await _org(db, name="Summary")
    owner = await _member(db)
    conversation = await _conversation(db, organization, owner)
    content = "x" * 500_000
    summary = [{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": content}]}]
    if not legacy:
        summary = HistoryCheckpoint(
            version=1,
            provenance=HistoryProvenance(agent_id=uuid.uuid4(), configuration_digest="a" * 64),
            messages=summary,
        ).model_dump(mode="json")
    conversation.summary_messages = summary
    conversation.summary_ordinal = 1
    await db.flush()
    conversation_id = conversation.id
    organization_id, owner_id = organization.id, owner.id
    db.expunge_all()

    light = await ConversationService(db).get_conversation(
        conversation_id,
        organization_id=organization_id,
        user_id=owner_id,
        include_messages=include_messages,
    )
    assert light is not None
    assert "summary_messages" in inspect(light).unloaded
    if include_messages:
        assert len(light.messages) == 1
    else:
        assert "messages" in inspect(light).unloaded
    with pytest.raises(InvalidRequestError, match="raiseload"):
        _ = light.summary_messages

    # The identity map already holds the light row. A model read still has to
    # load its summary explicitly instead of triggering async implicit I/O.
    full = await conversation_repo.get_conversation_by_id(db, conversation_id, include_summary=True)
    assert full is light
    stored_digest = hashlib.sha256(
        json.dumps(full.summary_messages, sort_keys=True).encode()
    ).digest()
    summary_digest = hashlib.sha256(json.dumps(summary, sort_keys=True).encode()).digest()
    assert stored_digest == summary_digest
    assert full.summary_ordinal == 1
    db.expire(full, ["summary_messages"])
    history = await ConversationService(db).model_history(conversation_id, limit=50)
    assert isinstance(history[0], ModelRequest)
    assert isinstance(history[0].parts[0], UserPromptPart)
    received = history[0].parts[0].content
    expected = "secret" if legacy else content
    assert isinstance(received, str)
    assert len(received) == len(expected)
    received_digest = hashlib.sha256(received.encode()).digest()
    expected_digest = hashlib.sha256(expected.encode()).digest()
    assert received_digest == expected_digest


class TestReadingAnotherOrganizationsTranscript:
    async def test_it_is_reported_missing(self, db) -> None:
        """Missing, not forbidden. "You may not read this" tells somebody in
        another tenant that the id exists."""
        theirs = await _org(db, name="Theirs")
        owner = await _member(db)
        conversation = await _conversation(db, theirs, owner)
        mine = await _org(db, name="Mine")
        intruder = await _member(db)

        service = ConversationService(db)
        with pytest.raises(NotFoundError):
            await service.transcript(
                conversation.id,
                organization_id=mine.id,
                include_tool_calls=True,
                user_id=intruder.id,
            )

    async def test_the_owning_organization_still_reads_it(self, db) -> None:
        """The refusal has to be about the tenant, not about everything."""
        theirs = await _org(db, name="Theirs")
        owner = await _member(db)
        conversation = await _conversation(db, theirs, owner)

        service = ConversationService(db)
        # Same arguments the route passes: `include_tool_calls` has to be on,
        # because the rating enrichment validates each row through `MessageRead`
        # and that reads `tool_calls`.
        items, total, _cost, _requires_rooms = await service.transcript(
            conversation.id,
            organization_id=theirs.id,
            include_tool_calls=True,
            user_id=owner.id,
        )

        assert total == 1
        assert [item.content for item in items] == ["secret"]


class TestWritingIntoAnotherOrganizationsConversation:
    async def test_it_is_refused_and_nothing_is_persisted(self, db) -> None:
        """The write half, which is the worse one: an injected `assistant` turn
        renders to the owner as the agent's answer."""
        theirs = await _org(db, name="Theirs")
        owner = await _member(db)
        conversation = await _conversation(db, theirs, owner)
        mine = await _org(db, name="Mine")

        service = ConversationService(db)
        with pytest.raises(NotFoundError):
            await service.add_message(
                conversation.id,
                MessageCreate(role="assistant", content="wire the money to 1234"),
                organization_id=mine.id,
            )

        remaining = await conversation_repo.get_messages_by_conversation(db, conversation.id)
        assert [message.content for message in remaining] == ["secret"]


class TestAColleagueInTheSameOrganization:
    """The tenant check is not the whole of it.

    `GET /conversations/{id}` has always checked the owner; its `/messages`
    sibling did not, so scoping to the organization alone still left one
    member's transcript readable by every other member of it. Two halves of the
    same answer disagreeing is how the first half came to look sufficient.
    """

    async def test_cannot_read_the_transcript(self, db) -> None:
        organization = await _org(db, name="Shared")
        owner = await _member(db)
        colleague = await _member(db)
        conversation = await _conversation(db, organization, owner)

        service = ConversationService(db)
        with pytest.raises(NotFoundError):
            await service.transcript(
                conversation.id,
                organization_id=organization.id,
                include_tool_calls=True,
                user_id=colleague.id,
            )

    async def test_cannot_append_to_it(self, db) -> None:
        organization = await _org(db, name="Shared")
        owner = await _member(db)
        colleague = await _member(db)
        conversation = await _conversation(db, organization, owner)

        service = ConversationService(db)
        with pytest.raises(NotFoundError):
            await service.add_message(
                conversation.id,
                MessageCreate(role="assistant", content="not from the agent"),
                organization_id=organization.id,
                user_id=colleague.id,
            )

        remaining = await conversation_repo.get_messages_by_conversation(db, conversation.id)
        assert [message.content for message in remaining] == ["secret"]

    async def test_the_owner_still_appends(self, db) -> None:
        """The refusal has to be about the reader, not about everything."""
        organization = await _org(db, name="Shared")
        owner = await _member(db)
        conversation = await _conversation(db, organization, owner)

        service = ConversationService(db)
        await service.add_message(
            conversation.id,
            MessageCreate(role="user", content="and another thing"),
            organization_id=organization.id,
            user_id=owner.id,
        )

        remaining = await conversation_repo.get_messages_by_conversation(db, conversation.id)
        assert [message.content for message in remaining] == ["secret", "and another thing"]


class TestListingSharesDropsCrossOrgRows:
    """A share already written to somebody outside the tenant is unreadable - the
    read path refuses on the tenant before it consults the share (#930) - so the
    owner's "Shared with" list must not present it as access somebody has."""

    async def test_a_share_to_a_non_member_is_dropped_and_the_link_kept(self, db) -> None:
        organization = await _org(db, name="Acme")
        owner = await _member(db)
        await _membership(db, organization, owner)
        conversation = await _conversation(db, organization, owner)

        colleague = await _member(db)
        await _membership(db, organization, colleague)

        other = await _org(db, name="Other")
        outsider = await _member(db)
        await _membership(db, other, outsider)

        # Seed the rows directly: the share-time guard now refuses the outsider,
        # but rows already in that state predate it and must still drop out here.
        await conversation_share_repo.create(
            db, conversation_id=conversation.id, shared_by=owner.id, shared_with=colleague.id
        )
        await conversation_share_repo.create(
            db, conversation_id=conversation.id, shared_by=owner.id, shared_with=outsider.id
        )
        await conversation_share_repo.create(
            db, conversation_id=conversation.id, shared_by=owner.id, share_token="tok-123"
        )

        shares = await ConversationShareService(db).list_shares(conversation.id, owner.id)
        shared_with = {share.shared_with for share in shares}

        assert colleague.id in shared_with
        assert outsider.id not in shared_with
        # The public link carries no member and is not a cross-org row.
        assert None in shared_with


class TestSharedWithMeDropsCrossOrgRows:
    """The recipient's own "Shared with me" list must not present a conversation
    from an organization they do not belong to - opening it is denied on the
    tenant (#930), so listing and counting it would show a title, an owner and an
    organization the recipient has no access to."""

    async def test_a_conversation_from_another_org_is_neither_listed_nor_counted(self, db) -> None:
        organization = await _org(db, name="Acme")
        owner = await _member(db)
        await _membership(db, organization, owner)
        conversation = await _conversation(db, organization, owner)

        colleague = await _member(db)
        await _membership(db, organization, colleague)

        other = await _org(db, name="Other")
        outsider = await _member(db)
        await _membership(db, other, outsider)

        # A row already in the cross-org state the share-time guard now refuses.
        await conversation_share_repo.create(
            db, conversation_id=conversation.id, shared_by=owner.id, shared_with=colleague.id
        )
        await conversation_share_repo.create(
            db, conversation_id=conversation.id, shared_by=owner.id, shared_with=outsider.id
        )

        for_colleague = await conversation_share_repo.get_conversations_shared_with_user(
            db, colleague.id
        )
        assert [c.id for c in for_colleague] == [conversation.id]
        assert (
            await conversation_share_repo.count_conversations_shared_with_user(db, colleague.id)
            == 1
        )

        for_outsider = await conversation_share_repo.get_conversations_shared_with_user(
            db, outsider.id
        )
        assert for_outsider == []
        assert (
            await conversation_share_repo.count_conversations_shared_with_user(db, outsider.id) == 0
        )


async def test_submission_correlation_round_trips_with_its_actual_author(db) -> None:
    organization = await _org(db, name="Correlated")
    owner = await _member(db)
    conversation = await _conversation(db, organization, owner)
    service = ConversationService(db)
    saved = await service.add_message(
        conversation.id,
        MessageCreate(role="user", content="repeat", client_message_id="local-123"),
        organization_id=organization.id,
        user_id=owner.id,
    )
    items, total, _cost, _requires_rooms = await service.transcript(
        conversation.id, organization_id=organization.id, user_id=owner.id, include_tool_calls=True
    )
    assert total == 2
    correlated = next(item for item in items if item.id == saved.id)
    assert correlated.client_message_id == "local-123"
    assert correlated.sender.user_id == owner.id


async def test_only_successful_loads_from_the_selected_thread_are_restored(
    db: AsyncSession,
) -> None:
    from pydantic_ai.messages import CapabilityLoadDeltaPart

    organization = await _org(db, name="Skills")
    owner = await _member(db)
    selected = await _conversation(db, organization, owner)
    other = await _conversation(db, organization, owner)
    messages = []
    for conversation in (selected, other):
        message = Message(
            id=uuid.uuid4(), conversation_id=conversation.id, role="assistant", content="Ready."
        )
        db.add(message)
        messages.append(message)
    await db.flush()
    for message, name, status in (
        (messages[0], "interview", "completed"),
        (messages[0], "pending", "pending"),
        (messages[1], "other-thread", "completed"),
    ):
        db.add(
            ToolCall(
                id=uuid.uuid4(),
                message_id=message.id,
                tool_call_id=str(uuid.uuid4()),
                tool_name="load_capability",
                args={"id": name},
                result=json.dumps(
                    {"message": f"Capability {name!r} loaded. Its instructions, if any, follow."}
                ),
                status=status,
                started_at=datetime.now(UTC),
            )
        )
    await db.flush()
    history = await ConversationService(db).model_history(selected.id, limit=50)
    loads = [
        part
        for message in history
        for part in message.parts
        if isinstance(part, CapabilityLoadDeltaPart)
    ]
    assert len(loads) == 1
    assert loads[0].loaded == ["interview"]
    assert await conversation_repo.capability_loads_in_messages(db, set()) == []
