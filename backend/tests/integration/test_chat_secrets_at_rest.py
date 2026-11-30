"""A person's turn is stored without the credentials typed into it, on every way it is written."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import conversation as repo

pytestmark = [pytest.mark.anyio, pytest.mark.security]

KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"


async def _conversation(db: AsyncSession) -> Conversation:
    owner = User(
        id=uuid4(), email=f"{uuid4().hex}@example.com", hashed_password="x", is_active=True
    )
    db.add(owner)
    await db.flush()
    org = Organization(id=uuid4(), name="Keys", slug=uuid4().hex, created_by_user_id=owner.id)
    db.add(org)
    await db.flush()
    conversation = Conversation(id=uuid4(), user_id=owner.id, organization_id=org.id, title="K")
    db.add(conversation)
    await db.flush()
    return conversation


def _texts(message: Message) -> str:
    return " ".join(
        text
        for text in (message.content, message.model_content, message.attachment_context)
        if text is not None
    )


async def test_a_key_is_kept_out_of_a_typed_turn_a_thread_post_and_a_fork(db: AsyncSession):
    """A turn written before this was so keeps its words until somebody removes it, and
    a fork copies it without them."""
    conversation = await _conversation(db)
    typed = await repo.create_message(
        db,
        conversation_id=conversation.id,
        role="user",
        content=f"deploy with {KEY}",
        model_content=f"deploy with {KEY}",
        attachment_context=f"\nconfig.env holds {KEY}",
    )
    await repo.set_model_content(
        db, message_id=typed.id, conversation_id=conversation.id, content=f"again {KEY}"
    )
    await repo.set_attachment_context(
        db, message_id=typed.id, conversation_id=conversation.id, context=f"\nagain {KEY}"
    )
    assert await repo.add_channel_reference(
        db,
        conversation_id=conversation.id,
        source_id="post-1",
        content=f"the bot token is {KEY}",
        identity_id=None,
        posted_at=None,
    )
    earlier = Message(conversation_id=conversation.id, role="user", content=f"old {KEY}")
    db.add(earlier)
    await db.flush()

    fork = await repo.fork_conversation(db, source=conversation, through=earlier, copy_bytes=0)

    rows = (
        (
            await db.execute(
                select(Message)
                .where(Message.conversation_id.in_([conversation.id, fork.id]))
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    kept = [row for row in rows if row.id != earlier.id]
    assert len(kept) == 5
    assert all(KEY not in _texts(row) for row in kept)
    assert all("[redacted" in row.content for row in kept)
    assert KEY in earlier.content


async def test_a_fork_scrubs_legacy_human_answers_without_rewriting_the_original(db: AsyncSession):
    conversation = await _conversation(db)
    earlier = Message(
        conversation_id=conversation.id,
        role="assistant",
        content="Received.",
        parts=[
            {"type": "ask_user", "question": "Credential?", "answer": f"Use {KEY}"},
            {"type": "steer", "text": f"Deploy with {KEY}"},
            {"type": "text", "text": "Received."},
        ],
        tool_calls=[
            ToolCall(
                tool_call_id="ask",
                tool_name="renamed_question",
                tool_id="ask_user_question",
                args={"questions": []},
                result=f'{{"Credential": "{KEY}"}}',
                status="completed",
                started_at=datetime.now(UTC),
            )
        ],
    )
    db.add(earlier)
    await db.flush()

    fork = await repo.fork_conversation(db, source=conversation, through=earlier, copy_bytes=0)
    copied = (
        await db.execute(select(Message).where(Message.conversation_id == fork.id))
    ).scalar_one()
    calls = (
        (await db.execute(select(ToolCall).where(ToolCall.message_id == copied.id))).scalars().all()
    )

    assert KEY not in str(copied.parts)
    assert copied.parts[0]["answer"] == "Use [redacted:anthropic_key]"
    assert copied.parts[1]["text"] == "Deploy with [redacted:anthropic_key]"
    assert copied.content == "Received."
    assert calls[0].result == '{"Credential": "[redacted:anthropic_key]"}'
    assert KEY in str(earlier.parts) and KEY in earlier.tool_calls[0].result
