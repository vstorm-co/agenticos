"""The rule revision records a rule's refusals and composes with other `decided_via` values."""

import importlib.util
from pathlib import Path
from types import ModuleType
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_VIA = "tool_approvals_ck_tool_approval_decided_via_check"
_BEFORE = ("click", "standing", "plan", "reviewer", "judge")


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "tool_approval_rule_migration", Path("alembic/versions/0519_tool_approval_by_rule.py")
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


async def _allowed(connection: AsyncConnection) -> str:
    return await connection.scalar(
        text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = :name AND conrelid = 'tool_approvals'::regclass"
        ),
        {"name": _VIA},
    )


@pytest.mark.parametrize("before", [_BEFORE, (*_BEFORE, "rule")])
async def test_it_keeps_every_value_it_found_and_will_not_lose_a_refusal(
    engine: AsyncEngine, before: tuple[str, ...]
) -> None:
    migration = _migration()
    schema = f"rule_migration_{uuid4().hex}"
    listed = ", ".join(f"'{value}'" for value in before)

    def change(sync_connection: Connection, direction: str) -> None:
        with Operations.context(MigrationContext.configure(sync_connection)):
            getattr(migration, direction)()

    async with engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        await connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        await connection.execute(
            text(
                "CREATE TABLE tool_approvals (id integer PRIMARY KEY, status varchar(16), "
                f"decided_via varchar(16), CONSTRAINT {_VIA} CHECK (decided_via IN ({listed})))"
            )
        )
        await connection.execute(text("INSERT INTO tool_approvals VALUES (1, 'approved', 'click')"))

        await connection.run_sync(change, "upgrade")
        allowed = await _allowed(connection)
        assert all(f"'{value}'" in allowed for value in (*_BEFORE, "rule"))
        asked = await connection.scalar(text("SELECT required_by_org FROM tool_approvals"))
        assert asked is False
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(
                    text("INSERT INTO tool_approvals VALUES (2, 'approved', 'rule')")
                )
        await connection.execute(text("INSERT INTO tool_approvals VALUES (2, 'rejected', 'rule')"))

        with pytest.raises(DBAPIError, match="cannot be downgraded"):
            async with connection.begin_nested():
                await connection.run_sync(change, "downgrade")
        await connection.execute(text("DELETE FROM tool_approvals WHERE id = 2"))
        await connection.run_sync(change, "downgrade")
        allowed = await _allowed(connection)
        assert all(f"'{value}'" in allowed for value in _BEFORE)
        assert "'rule'" not in allowed
        await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
