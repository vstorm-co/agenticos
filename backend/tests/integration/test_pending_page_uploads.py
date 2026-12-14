"""A public page's pending bytes and expiry against PostgreSQL."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.db.models.agent import Agent
from app.db.models.agent_embed import AgentEmbed
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import chat_file_repo

pytestmark = pytest.mark.anyio


async def test_page_capacity_and_cleanup_exclude_submitted_and_member_files(
    db: AsyncSession,
) -> None:
    owner = User(email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(owner)
    await db.flush()
    org = Organization(name="Test", slug=f"embed-{uuid4().hex}", created_by_user_id=owner.id)
    db.add(org)
    await db.flush()
    agent = Agent(
        name="Help",
        slug=f"help-{uuid4().hex}",
        owner_user_id=owner.id,
        organization_id=org.id,
        visibility="private",
        draft_spec=AgentSpec(name="Help").model_dump(mode="json"),
    )
    chat = Conversation(organization_id=org.id, user_id=owner.id, title="Public")
    db.add_all([agent, chat])
    await db.flush()
    msg = Message(conversation_id=chat.id, role="user", content="File")
    page = AgentEmbed(
        agent_id=agent.id,
        organization_id=org.id,
        owner_user_id=owner.id,
        kind="page",
        config={"kind": "page", "allow_files": True},
        name="Contact",
        allowed_origins=[],
        public_key=uuid4().hex,
    )
    db.add_all([page, msg])
    await db.flush()
    now = datetime.now(UTC)
    stale = now - timedelta(days=2)
    for name, origin, sent, created in [
        ("pending", page.id, None, stale),
        ("new", page.id, None, now),
        ("submitted", page.id, msg.id, stale),
        ("member", None, None, stale),
        ("other", uuid4(), None, now),
    ]:
        db.add(
            ChatFile(
                organization_id=org.id,
                user_id=owner.id,
                filename=name,
                file_type="text",
                mime_type="text/plain",
                size=9,
                storage_path=name,
                source_embed_id=origin,
                message_id=sent,
                created_at=created,
            )
        )
    await db.flush()
    assert await chat_file_repo.pending_page_uploads(db, page) == (2, 18)
    page.is_active = False
    await db.flush()
    assert await chat_file_repo.pending_page_uploads(db, page) is None
    await db.delete(page)
    await db.flush()
    assert await chat_file_repo.expire_page_uploads(
        db, cutoff=now - timedelta(days=1), limit=500
    ) == ["pending"]
    names = await db.scalars(select(ChatFile.filename).where(ChatFile.organization_id == org.id))
    assert set(names) == {"submitted", "member", "other", "new"}
