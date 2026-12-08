"""The lock a credential rotation takes on its row."""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.repositories import organization_secret as secret_repo

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_a_rotation_locks_without_blocking_inserts_that_reference_the_secret() -> None:
    """`FOR UPDATE` would deadlock with a model profile created on the secret, whose
    foreign-key check takes `FOR KEY SHARE` after the profile's own advisory lock."""
    db = MagicMock(execute=AsyncMock())

    await secret_repo.get_for_rotation(db, uuid.uuid4(), organization_id=uuid.uuid4())

    statement = db.execute.await_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert sql.rstrip().endswith("FOR NO KEY UPDATE")
    assert statement.get_execution_options()["populate_existing"] is True
