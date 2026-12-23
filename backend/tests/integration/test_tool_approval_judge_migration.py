"""The judge revision records a judge's refusals and composes with other `decided_via` values."""

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_VIA = "tool_approvals_ck_tool_approval_decided_via_check"


def _migration():
    spec = importlib.util.spec_from_file_location(
        "tool_approval_judge_migration", Path("alembic/versions/0502_tool_approval_judge.py")
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


async def _via(connection: AsyncConnection) -> str:
    return await connection.scalar(
        text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = :name AND conrelid = 'tool_approvals'::regclass"
        ),
        {"name": _VIA},
    )


async def _refused(connection: AsyncConnection, statement: str) -> None:
    with pytest.raises(IntegrityError):
        async with connection.begin_nested():
            await connection.execute(text(statement))


@pytest.mark.parametrize(
    "before", [("click", "standing", "plan"), ("click", "standing", "plan", "reviewer")]
)
async def test_the_judge_revision_keeps_every_value_it_found_and_reverses_cleanly(
    engine: AsyncEngine, before: tuple[str, ...]
) -> None:
    migration = _migration()
    schema = f"judge_migration_{uuid4().hex}"
    listed = ", ".join(f"'{value}'" for value in before)
    async with engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        await connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        await connection.execute(
            text(
                "CREATE TABLE tool_approvals (id integer PRIMARY KEY, status varchar(16), "
                f"decided_via varchar(16), CONSTRAINT {_VIA} CHECK (decided_via IN ({listed})))"
            )
        )
        await connection.execute(
            text(
                "INSERT INTO tool_approvals (id, status, decided_via) VALUES (1, 'approved', 'click')"
            )
        )

        def change(sync_connection, direction: str) -> None:
            with Operations.context(MigrationContext.configure(sync_connection)):
                getattr(migration, direction)()

        await connection.run_sync(change, "upgrade")
        allowed = await _via(connection)
        assert all(f"'{value}'" in allowed for value in (*before, "judge"))
        await connection.execute(
            text(
                "INSERT INTO tool_approvals (id, status, decided_via, decided_by_judge) "
                "VALUES (2, 'rejected', 'judge', 'injection')"
            )
        )
        await _refused(
            connection,
            "INSERT INTO tool_approvals (id, status, decided_via, decided_by_judge) "
            "VALUES (3, 'approved', 'judge', 'injection')",
        )
        await _refused(
            connection,
            "INSERT INTO tool_approvals (id, status, decided_via) VALUES (3, 'rejected', 'judge')",
        )
        await _refused(
            connection,
            "INSERT INTO tool_approvals (id, status, decided_via, decided_by_judge) "
            "VALUES (3, 'rejected', 'click', 'injection')",
        )

        with pytest.raises(DBAPIError, match="refused by a judge exist"):
            async with connection.begin_nested():
                await connection.run_sync(change, "downgrade")
        await connection.execute(text("DELETE FROM tool_approvals WHERE id = 2"))
        await connection.run_sync(change, "downgrade")
        allowed = await _via(connection)
        assert "'judge'" not in allowed
        assert all(f"'{value}'" in allowed for value in before)
        assert await connection.scalar(text("SELECT count(*) FROM tool_approvals")) == 1

        await connection.run_sync(change, "upgrade")
        assert "'judge'" in await _via(connection)
        await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
