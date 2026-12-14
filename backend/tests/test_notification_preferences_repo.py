"""The bulk preference upsert builds and runs exactly one statement."""

import uuid
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql

from app.repositories import notification as notification_repo

pytestmark = pytest.mark.anyio


async def test_bulk_upsert_executes_one_multi_row_statement():
    db = AsyncMock()
    user_id = uuid.uuid4()

    await notification_repo.upsert_channel_preferences(
        db,
        user_id=user_id,
        pairs=[("run_failed", "email", False), ("run_completed", "push", True)],
    )

    db.execute.assert_awaited_once()
    stmt = db.execute.await_args.args[0]
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "ON CONFLICT ON CONSTRAINT uq_notification_preferences_user_event_channel" in sql
    assert "DO UPDATE SET enabled = excluded.enabled, updated_at = now()" in sql
    params = compiled.params
    assert [params[f"event_type_m{n}"] for n in range(2)] == ["run_failed", "run_completed"]
    assert [params[f"channel_m{n}"] for n in range(2)] == ["email", "push"]
    assert [params[f"enabled_m{n}"] for n in range(2)] == [False, True]
    assert {params[f"user_id_m{n}"] for n in range(2)} == {user_id}
