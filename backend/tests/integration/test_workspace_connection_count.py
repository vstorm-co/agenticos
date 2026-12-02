"""How many workspaces a connection has opened, on a real Postgres.

A connection that has opened any is not switched to or from boxd, so the count
must see every workspace on it and none on another connection.
"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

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


@pytest.mark.parametrize("old_kind,new_kind", [("e2b", "boxd"), ("boxd", "e2b")])
async def test_first_workspace_refuses_a_connection_kind_changed_after_resolution(
    db: AsyncSession, engine: AsyncEngine, old_kind: str, new_kind: str
) -> None:
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.agents.capabilities.sandbox import SandboxConfig
    from app.agents.capabilities.sandbox._identity import WorkspaceIdentity
    from app.core.exceptions import ConcurrentChangeError
    from app.repositories import sandbox_connection as connection_repo
    from app.services.sandbox_connection import ResolvedConnection, SandboxConnectionService
    from app.services.sandbox_workspace import SandboxWorkspaceService

    founder = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com", hashed_password="x")
    db.add(founder)
    await db.flush()
    organization = Organization(
        id=uuid.uuid4(), name="Acme", slug=uuid.uuid4().hex, created_by_user_id=founder.id
    )
    db.add(organization)
    await db.flush()
    row = await _connection(db, organization)
    row.kind = old_kind
    await db.commit()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    key = f"first-{uuid.uuid4().hex}"
    async with factory() as opening:
        resolved_row = await connection_repo.get(opening, row.id, organization_id=organization.id)
        assert resolved_row is not None
        resolved = ResolvedConnection(row=resolved_row, token="tenant-key")
        # The opener resolved the old provider before the updater sees zero workspaces.
        async with factory() as changing:
            changing_row = await connection_repo.get(
                changing, row.id, organization_id=organization.id, for_update=True
            )
            assert changing_row is not None
            await SandboxConnectionService(changing)._refuse_switching_with_sandboxes(changing_row)
            await connection_repo.update_connection(
                changing, connection=changing_row, update_data={"kind": new_kind}
            )
            await changing.commit()
        assert resolved.kind == old_kind
        with pytest.raises(ConcurrentChangeError):
            await SandboxWorkspaceService(opening)._open_service(
                SandboxConfig(backend="service"),
                WorkspaceIdentity(
                    organization_id=organization.id,
                    agent_id=None,
                    run_id=None,
                    user_id=str(founder.id),
                ),
                key,
                "user",
                resolved,
            )
        # Agent cleanup may catch the open refusal and commit terminal state.
        await opening.commit()
    assert (
        await workspace_repo.get_by_key(db, organization_id=organization.id, scope_key=key) is None
    )
