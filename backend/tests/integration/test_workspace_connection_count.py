"""How many workspaces a connection has opened, on a real Postgres.

A connection that has opened any is not switched to or from boxd, so the count
must see every workspace on it and none on another connection.
"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.organization import Organization
from app.db.models.sandbox_connection import SandboxConnection
from app.db.models.user import User
from app.repositories import agent_workspace as workspace_repo

pytestmark = pytest.mark.anyio


async def _connection(db: AsyncSession, organization: Organization) -> SandboxConnection:
    connection = SandboxConnection(
        id=uuid.uuid4(), organization_id=organization.id, name=uuid.uuid4().hex, kind="e2b"
    )
    db.add(connection)
    await db.flush()
    return connection


async def test_only_the_workspaces_on_a_connection_are_counted(db: AsyncSession) -> None:
    founder = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com", hashed_password="x")
    db.add(founder)
    await db.flush()
    organization = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=founder.id,
    )
    db.add(organization)
    await db.flush()
    connection = await _connection(db, organization)
    other = await _connection(db, organization)
    for target in (connection, connection, other):
        await workspace_repo.create(
            db,
            organization_id=organization.id,
            agent_id=None,
            scope="project",
            scope_key=f"count-{uuid.uuid4().hex[:16]}",
            backend="service",
            connection_id=target.id,
        )

    assert await workspace_repo.count_on_connection(db, connection_id=connection.id) == 2
    assert await workspace_repo.count_on_connection(db, connection_id=other.id) == 1
