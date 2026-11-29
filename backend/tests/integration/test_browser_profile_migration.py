"""A rollback must preserve every remote profile cleanup receipt until erasure."""

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.mark.parametrize("invalidated", [False, True])
async def test_profile_downgrade_refuses_live_and_pending_remote_cleanup_receipts(
    db: AsyncSession,
    invalidated: bool,
) -> None:
    path = Path(__file__).resolve().parents[2] / "alembic/versions/0387_private_browser_profiles.py"
    spec = importlib.util.spec_from_file_location("private_browser_profile_migration", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def round_trip(session: Session) -> None:
        connection = session.connection()
        identity = uuid4()
        connection.execute(
            text(
                "INSERT INTO browser_profiles "
                "(id,vault_organization_id,vault_user_id,scope,logical_key,sealed_state,secret_key_version,invalidated) "
                "VALUES (:id,:org,:user,'user',:logical,'sealed-cleanup-receipt',1,:invalidated)"
            ),
            {
                "id": identity,
                "org": uuid4(),
                "user": uuid4(),
                "logical": "a" * 64,
                "invalidated": invalidated,
            },
        )
        with Operations.context(MigrationContext.configure(connection)):
            with pytest.raises(RuntimeError, match="drain their remote cleanup jobs"):
                migration.downgrade()
            assert (
                connection.scalar(
                    text("SELECT sealed_state FROM browser_profiles WHERE id=:id"), {"id": identity}
                )
                == "sealed-cleanup-receipt"
            )
            assert "browser_profiles_active_scope_idx" in {
                index["name"] for index in inspect(connection).get_indexes("browser_profiles")
            }
            # The worker removes the receipt only after remote deletion succeeds.
            connection.execute(text("DELETE FROM browser_profiles WHERE id=:id"), {"id": identity})
            migration.downgrade()
            assert "browser_profiles" not in inspect(connection).get_table_names()
            migration.upgrade()
            assert "browser_profiles" in inspect(connection).get_table_names()

    await db.run_sync(round_trip)
