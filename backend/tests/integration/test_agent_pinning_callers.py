"""Which agents pin a delegate, read from what they publish, inside one organization."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.db.models.agent import Agent, AgentVersion
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import agent_repo

pytestmark = pytest.mark.anyio


async def _organization(db: AsyncSession) -> tuple[UUID, UUID]:
    user = User(email=f"{uuid4()}@example.com", hashed_password="x")
    db.add(user)
    await db.flush()
    organization = Organization(name="Acme", slug=f"acme-{uuid4()}", created_by_user_id=user.id)
    db.add(organization)
    await db.flush()
    return organization.id, user.id


async def _agent(
    db: AsyncSession,
    organization_id: UUID,
    user_id: UUID,
    name: str,
    *,
    published: dict[str, Any] | None,
    draft: dict[str, Any] | None = None,
    status: str = "published",
) -> Agent:
    agent = Agent(
        organization_id=organization_id,
        owner_user_id=user_id,
        created_by_user_id=user_id,
        name=name,
        slug=f"{name.lower().replace(' ', '-')}-{uuid4().hex[:6]}",
        visibility="org",
        status=status,
        draft_spec=draft or published or AgentSpec(name=name).model_dump(mode="json"),
    )
    db.add(agent)
    await db.flush()
    if published is not None:
        version = AgentVersion(
            organization_id=organization_id, agent_id=agent.id, version=1, spec=published
        )
        db.add(version)
        await db.flush()
        agent.current_version_id = version.id
        await db.flush()
    return agent


def _pinning(name: str, *delegates: UUID) -> dict[str, Any]:
    return AgentSpec(
        name=name,
        subagents=[
            {"agent_id": str(delegate), "agent_version_id": str(uuid4())} for delegate in delegates
        ],
    ).model_dump(mode="json")


async def test_only_live_agents_publishing_a_pin_in_the_same_organization_are_callers(
    db: AsyncSession,
) -> None:
    organization_id, user_id = await _organization(db)
    delegate = await _agent(db, organization_id, user_id, "Backend", published=None, status="draft")
    other = uuid4()
    lead = await _agent(
        db, organization_id, user_id, "Lead", published=_pinning("Lead", other, delegate.id)
    )
    await _agent(db, organization_id, user_id, "Unrelated", published=_pinning("Unrelated", other))
    await _agent(
        db,
        organization_id,
        user_id,
        "Draft only",
        published=AgentSpec(name="Draft only").model_dump(mode="json"),
        draft=_pinning("Draft only", delegate.id),
    )
    await _agent(
        db,
        organization_id,
        user_id,
        "Retired",
        published=_pinning("Retired", delegate.id),
        status="archived",
    )
    elsewhere, someone = await _organization(db)
    await _agent(db, elsewhere, someone, "Foreign", published=_pinning("Foreign", delegate.id))

    pairs = await agent_repo.pinning_callers(
        db, agent_id=delegate.id, organization_id=organization_id
    )

    assert [(agent.id, version.id) for agent, version in pairs] == [
        (lead.id, lead.current_version_id)
    ]
