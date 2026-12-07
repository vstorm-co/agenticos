"""A message keeps why its answer was partial, whatever happens to the run."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, PartialReason
from app.db.models.conversation import Conversation, Message
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import conversation as repo

pytestmark = pytest.mark.anyio


async def _conversation(db: AsyncSession) -> Conversation:
    owner = User(
        id=uuid4(), email=f"{uuid4().hex}@example.com", hashed_password="x", is_active=True
    )
    db.add(owner)
    await db.flush()
    org = Organization(id=uuid4(), name="Partial", slug=uuid4().hex, created_by_user_id=owner.id)
    db.add(org)
    await db.flush()
    conversation = Conversation(id=uuid4(), user_id=owner.id, organization_id=org.id, title="P")
    db.add(conversation)
    await db.flush()
    return conversation


async def test_the_reason_stays_on_the_row_when_the_run_is_deleted(db: AsyncSession) -> None:
    conversation = await _conversation(db)
    agent = Agent(
        organization_id=conversation.organization_id, name="Helper", slug=f"h-{uuid4().hex[:8]}"
    )
    db.add(agent)
    await db.flush()
    run = AgentRun(
        organization_id=conversation.organization_id,
        agent_id=agent.id,
        started_at=datetime.now(UTC),
        status="completed",
        partial_reason=PartialReason.GOAL_UNMET.value,
    )
    db.add(run)
    await db.flush()
    message = await repo.create_message(
        db,
        conversation_id=conversation.id,
        role="assistant",
        content="half",
        run_id=run.id,
        partial_reason=PartialReason.GOAL_UNMET,
    )
    message_id = message.id

    await db.execute(delete(AgentRun).where(AgentRun.id == run.id))
    await db.flush()
    db.expire_all()

    stored = (await db.execute(select(Message).where(Message.id == message_id))).scalar_one()
    assert stored.run_id is None
    assert stored.partial_reason == PartialReason.GOAL_UNMET.value


async def test_an_unknown_reason_is_refused(db: AsyncSession) -> None:
    conversation = await _conversation(db)
    db.add(
        Message(
            conversation_id=conversation.id,
            role="assistant",
            content="x",
            partial_reason="whatever",
        )
    )
    with pytest.raises(IntegrityError):
        await db.flush()
