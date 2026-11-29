"""Profile query boundaries; PostgreSQL integration tests verify actual constraints."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.browser_profile import BrowserProfile
from app.repositories import browser_profile as repository

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def db():
    value = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    value.execute.return_value = result
    return value


def query(db):
    compiled = db.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    return str(compiled), compiled.params


async def test_profile_lookup_requires_exact_person_tenant_and_non_orphan_identity(db):
    identity, organization, user, connection = uuid4(), uuid4(), uuid4(), uuid4()
    await repository.get(db, identity, organization_id=organization, user_id=user)
    sql, params = query(db)
    assert (
        identity in params.values() and organization in params.values() and user in params.values()
    )
    assert "browser_profiles.invalidated" in sql and "NOT (" in sql
    await repository.active(
        db,
        organization_id=organization,
        user_id=user,
        connection_id=connection,
        logical_key="a" * 64,
    )
    sql, params = query(db)
    assert {organization, user, connection, "a" * 64}.issubset(set(params.values()))
    assert "FOR UPDATE" in sql


async def test_revocation_and_cleanup_are_scoped_bounded_and_retry_lock_safe(db):
    organization, user = uuid4(), uuid4()
    await repository.invalidate_person(db, organization_id=organization, user_id=user)
    sql, params = query(db)
    assert organization in params.values() and user in params.values() and True in params.values()
    assert "UPDATE browser_profiles" in sql
    await repository.cleanup_candidates(db, limit=5)
    sql, params = query(db)
    assert "LIMIT" in sql and 5 in params.values()
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert (
        "connection_id IS NULL" in sql
        and "conversation_id IS NULL" in sql
        and "user_id IS NULL" in sql
    )


async def test_storage_helpers_flush_without_committing_the_callers_transaction(db):
    row = BrowserProfile(id=uuid4())
    await repository.add(db, row)
    db.add.assert_called_once_with(row)
    db.refresh.assert_awaited_once_with(row)
    await repository.delete(db, row)
    db.delete.assert_awaited_once_with(row)
    assert db.flush.await_count == 2
    db.commit.assert_not_awaited()
