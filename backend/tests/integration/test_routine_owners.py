"""Whose a routine is, on the lists that show it, against Postgres."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import CUSTOM_ROLE, Perm, Scope
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.repositories import agent_trigger_repo
from app.schemas.agent_trigger import TriggerRead
from app.services.agent_trigger import AgentTriggerService
from app.services.authz.types import Credential, Execution, Principal
from tests.integration.virtual_table_support import ctx_for, make_org, make_user

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _joined(db: AsyncSession, org: Organization, name: str | None) -> User:
    person = await make_user(db)
    person.full_name = name
    db.add(OrganizationMember(organization_id=org.id, user_id=person.id, role="member"))
    await db.flush()
    return person


async def _routine(db: AsyncSession, agent: Agent, creator: User) -> AgentTrigger:
    return await agent_trigger_repo.create(
        db,
        organization_id=agent.organization_id,
        agent_id=agent.id,
        created_by_user_id=creator.id,
        prompt="Summarise the orders",
        name=None,
        trigger_type="schedule",
        schedule_kind="interval",
        interval_seconds=600,
        cron_expression=None,
        event_source=None,
        event_config={},
        event_secret_encrypted=None,
        secret_key_version=None,
        environment_id=None,
        next_fire_at=datetime.now(UTC),
    )


async def _agent(db: AsyncSession, org: Organization, owner: User) -> Agent:
    agent = Agent(
        organization_id=org.id,
        owner_user_id=owner.id,
        name="Clerk",
        slug=f"clerk-{uuid.uuid4().hex[:8]}",
    )
    db.add(agent)
    await db.flush()
    return agent


async def _both_lists(
    db: AsyncSession, ctx: Principal, agent: Agent
) -> list[dict[uuid.UUID, TriggerRead]]:
    service = AgentTriggerService(db)
    everywhere, _ = await service.list_for_organization(ctx)
    return [
        {row.id: row for row in rows}
        for rows in (everywhere, await service.list_for_agent(ctx, agent.id))
    ]


async def test_a_routine_names_its_creator_until_they_leave(db: AsyncSession) -> None:
    """A name while they are a member here, and only that they left once they are not,
    also when they are now a member somewhere else or their account is gone."""
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    ana, unnamed, moved, deleted = [
        await _joined(db, org, name) for name in ("Ana Reyes", None, "Cy Moore", "Dee Park")
    ]
    people = (ana, unnamed, moved, deleted)
    routines = [(await _routine(db, agent, person)).id for person in people]
    unnamed_email = unnamed.email
    reader = ctx_for(owner, org)
    await db.execute(
        delete(OrganizationMember).where(
            OrganizationMember.organization_id == org.id, OrganizationMember.user_id == moved.id
        )
    )
    await make_org(db, owner=moved)
    await db.execute(delete(User).where(User.id == deleted.id))
    db.expire_all()
    await db.refresh(agent)

    for listed in await _both_lists(db, reader, agent):
        assert [
            (listed[routine].created_by_name, listed[routine].created_by_left)
            for routine in routines
        ] == [("Ana Reyes", False), (unnamed_email, False), (None, True), (None, True)]


async def test_without_the_right_to_see_members_only_the_readers_own_are_named(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    agent = await _agent(db, org, owner)
    ana, bo = [await _joined(db, org, name) for name in ("Ana Reyes", "Bo Lind")]
    mine, theirs = [await _routine(db, agent, person) for person in (ana, bo)]
    ctx = Principal(
        user_id=ana.id,
        organization_id=org.id,
        active_member_role=CUSTOM_ROLE,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        custom_role_id=uuid.uuid4(),
        role_perms=((Perm.AGENTS_VIEW, Scope.ALL), (Perm.AGENTS_CONFIGURATION, Scope.ALL)),
    )

    for listed in await _both_lists(db, ctx, agent):
        assert (listed[mine.id].created_by_name, listed[mine.id].created_by_left) == (
            "Ana Reyes",
            False,
        )
        assert (listed[theirs.id].created_by_name, listed[theirs.id].created_by_left) == (
            None,
            False,
        )
