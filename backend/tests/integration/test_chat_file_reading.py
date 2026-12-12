"""A chat attachment's read, against a real database (#3986).

The fence on `settle_reading` is SQL: a background read that finishes after a turn
switched the file to another reader must settle nothing. And the columns the reading
state lives in are CHECK-constrained, which only Postgres enforces.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import chat_file_repo, conversation_repo

pytestmark = pytest.mark.anyio


async def _pending(db, read_by: str) -> ChatFile:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    chat_file = await chat_file_repo.create(
        db,
        user_id=user.id,
        filename="scan.pdf",
        mime_type="application/pdf",
        size=10,
        storage_path="u/1/scan.pdf",
        file_type="pdf",
    )
    return await chat_file_repo.start_reading(
        db,
        db_file=chat_file,
        read_by=read_by,
        read_status="pending",
        parsed_content=None,
        read_id=uuid.uuid4(),
    )


async def test_a_read_settles_the_file_it_was_queued_for(db) -> None:
    chat_file = await _pending(db, "connection:one")
    assert chat_file.read_id is not None

    settled = await chat_file_repo.settle_reading(
        db,
        chat_file.id,
        read_id=chat_file.read_id,
        read_status="ready",
        parsed_content="# Contract",
        read_error=None,
    )
    await db.refresh(chat_file)

    assert settled is True
    assert (chat_file.read_status, chat_file.parsed_content) == ("ready", "# Contract")


async def test_a_read_a_turn_took_over_settles_nothing(db) -> None:
    chat_file = await _pending(db, "connection:one")
    queued = chat_file.read_id
    assert queued is not None
    await chat_file_repo.start_reading(
        db, db_file=chat_file, read_by="builtin", read_status="ready", parsed_content="built-in"
    )

    settled = await chat_file_repo.settle_reading(
        db,
        chat_file.id,
        read_id=queued,
        read_status="ready",
        parsed_content="late answer",
        read_error=None,
    )
    await db.refresh(chat_file)

    assert settled is False
    assert (chat_file.read_by, chat_file.parsed_content) == ("builtin", "built-in")
    assert chat_file.read_id is None


async def test_an_earlier_read_of_the_same_reader_settles_nothing(db) -> None:
    """A lost read's settler running after a turn queued another read (Codex on #3991)."""
    chat_file = await _pending(db, "connection:one")
    earlier = chat_file.read_id
    assert earlier is not None
    again = await chat_file_repo.start_reading(
        db,
        db_file=chat_file,
        read_by="connection:one",
        read_status="pending",
        parsed_content=None,
        read_id=uuid.uuid4(),
    )

    lost = await chat_file_repo.settle_reading(
        db,
        chat_file.id,
        read_id=earlier,
        read_status="failed",
        parsed_content=None,
        read_error="lost",
    )
    await db.refresh(chat_file)

    assert lost is False
    assert chat_file.read_status == "pending" and chat_file.read_id == again.read_id


async def test_a_new_row_is_ready_and_a_status_outside_the_four_is_refused(db) -> None:
    chat_file = await _pending(db, "builtin")
    await chat_file_repo.start_reading(
        db, db_file=chat_file, read_by="builtin", read_status="ready", parsed_content=None
    )
    assert chat_file.read_status == "ready"

    with pytest.raises(IntegrityError):
        await chat_file_repo.start_reading(
            db, db_file=chat_file, read_by="builtin", read_status="reading", parsed_content=None
        )


async def test_a_later_turn_finds_only_what_a_connection_read_since(db) -> None:
    """Codex on #3991: the text a parser read after its turn reaches later turns."""
    owner = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com", hashed_password="x")
    db.add(owner)
    await db.flush()
    organization = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=owner.id,
    )
    db.add(organization)
    await db.flush()
    conversation = Conversation(
        id=uuid.uuid4(), user_id=owner.id, organization_id=organization.id, title="Lease"
    )
    db.add(conversation)
    await db.flush()
    sent, other = (
        Message(id=uuid.uuid4(), conversation_id=conversation.id, role="user", content=text)
        for text in ("Summarise it", "Another")
    )
    db.add_all([sent, other])
    await db.flush()

    async def attached(message: Message, name: str, read_by: str, status: str) -> ChatFile:
        chat_file = await chat_file_repo.create(
            db,
            user_id=owner.id,
            filename=name,
            mime_type="application/pdf",
            size=10,
            storage_path=f"u/1/{name}",
            file_type="pdf",
        )
        chat_file.message_id = message.id
        return await chat_file_repo.start_reading(
            db,
            db_file=chat_file,
            read_by=read_by,
            read_status=status,
            parsed_content="# Lease" if status == "ready" else None,
        )

    read = await attached(sent, "lease.pdf", "connection:one", "ready")
    await attached(sent, "pending.pdf", "connection:one", "pending")
    failed = await attached(sent, "failed.pdf", "connection:one", "failed")
    await attached(sent, "builtin.pdf", "builtin", "ready")
    await attached(other, "other.pdf", "connection:one", "ready")

    found = await chat_file_repo.settled_since_sent(db, [sent.id])

    # A failure is how the read ended too, and later turns are told so (Codex on #3991).
    assert {chat_file.id for chat_file in found} == {read.id, failed.id}
    assert await chat_file_repo.settled_since_sent(db, []) == []


async def test_a_late_read_drops_the_checkpoint_over_its_message(db) -> None:
    """The checkpoint saved while it was pending said so for good (Codex on #3991)."""
    owner = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(owner)
    await db.flush()
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(organization)
    await db.flush()
    conversation = Conversation(
        id=uuid.uuid4(), user_id=owner.id, organization_id=organization.id, title="Lease"
    )
    db.add(conversation)
    await db.flush()
    sent = Message(id=uuid.uuid4(), conversation_id=conversation.id, role="user", content="Read")
    db.add(sent)
    await db.flush()
    await db.refresh(sent)
    conversation.summary_messages = {"messages": []}
    conversation.summary_ordinal = sent.ordinal
    await db.flush()
    revision = conversation.guardrail_revision
    linked = await _pending(db, "connection:one")
    linked.message_id = sent.id
    unlinked = await _pending(db, "connection:one")
    await db.flush()

    await conversation_repo.forget_history_from_file(db, unlinked.id)
    await db.refresh(conversation)
    assert conversation.summary_ordinal == sent.ordinal

    await conversation_repo.forget_history_from_file(db, linked.id)
    await db.refresh(conversation)
    assert (conversation.summary_messages, conversation.summary_ordinal) == (None, None)
    assert conversation.guardrail_revision == revision + 1

    # An API turn links its files only with its transcript, after the model answered.
    conversation.summary_messages = {"messages": []}
    conversation.summary_ordinal = sent.ordinal
    await db.flush()
    await conversation_repo.forget_history_from_message(db, sent.id)
    await db.refresh(conversation)
    assert (conversation.summary_ordinal, conversation.guardrail_revision) == (None, revision + 2)
