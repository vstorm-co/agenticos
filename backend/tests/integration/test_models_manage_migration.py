"""The 0496_models_manage revision on stored credential scopes.

Model profiles moved from `connections:manage` to `models:manage`. A key stores
the scopes it was issued with, so without the backfill a model manager's key
would stop managing models. The chain test never writes a key, so it cannot show
which lists gain a value and which are left alone.
"""

import importlib.util
import uuid
from pathlib import Path
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.api_key import ApiKey
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User

pytestmark = pytest.mark.anyio


def _migration() -> ModuleType:
    path = Path(__file__).parents[2] / "alembic/versions/0496_models_manage.py"
    spec = importlib.util.spec_from_file_location("models_manage_migration", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _run(db: AsyncSession, step: str) -> None:
    migration = _migration()

    def apply(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            getattr(migration, step)()

    connection = await db.connection()
    await connection.run_sync(apply)


async def _key(db: AsyncSession, *scopes: str) -> ApiKey:
    user = User(email=f"{uuid.uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(user)
    await db.flush()
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=user.id
    )
    db.add(organization)
    await db.flush()
    db.add(OrganizationMember(organization_id=organization.id, user_id=user.id, role="owner"))
    key = ApiKey(
        organization_id=organization.id,
        user_id=user.id,
        name="script",
        prefix=uuid.uuid4().hex[:16],
        key_hash=uuid.uuid4().hex * 2,
        scopes=list(scopes),
    )
    db.add(key)
    await db.flush()
    return key


async def test_a_key_that_managed_connections_keeps_managing_models(db: AsyncSession) -> None:
    key = await _key(db, "agents:view", "connections:manage")
    await _run(db, "upgrade")
    await db.refresh(key)
    assert sorted(key.scopes) == ["agents:view", "connections:manage", "models:manage"]

    await _run(db, "downgrade")
    await db.refresh(key)
    assert sorted(key.scopes) == ["agents:view", "connections:manage"]


async def test_a_key_without_connections_gains_nothing(db: AsyncSession) -> None:
    key = await _key(db, "agents:view", "connections:view")
    await _run(db, "upgrade")
    await db.refresh(key)
    assert sorted(key.scopes) == ["agents:view", "connections:view"]
