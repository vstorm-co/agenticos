"""The database, not the application, refuses an unknown `partial_reason`."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, PartialReason, RunStatus, RunSurface
from app.db.models.organization import Organization
from app.db.models.user import User

pytestmark = pytest.mark.anyio


async def _run(db: AsyncSession, reason: str | None) -> AgentRun:
    user = User(email=f"{uuid.uuid4().hex}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    org = Organization(name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id)
    db.add(org)
    await db.flush()
    agent = Agent(organization_id=org.id, name="a", slug=f"a-{uuid.uuid4().hex[:8]}")
    db.add(agent)
    await db.flush()
    run = AgentRun(
        organization_id=org.id,
        agent_id=agent.id,
        surface=RunSurface.WEB.value,
        status=RunStatus.COMPLETED.value,
        partial_reason=reason,
    )
    db.add(run)
    await db.flush()
    return run


@pytest.mark.parametrize("reason", [None, *(item.value for item in PartialReason)])
async def test_every_defined_value_and_null_is_accepted(
    db: AsyncSession, reason: str | None
) -> None:
    run = await _run(db, reason)

    stored = await db.scalar(
        text("SELECT partial_reason FROM agent_runs WHERE id = :id"), {"id": run.id}
    )
    assert stored == reason


async def test_an_unknown_value_is_refused(db: AsyncSession) -> None:
    with pytest.raises(IntegrityError, match="partial_reason"):
        await _run(db, "tired")
