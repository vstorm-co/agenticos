"""0437 builds the indexes the Housekeeping detail panel reads one resource through.

Driven against a real database because the migration asks `pg_index` whether each
index is valid, and the cases that matter are a concurrent build that failed and one
still running, which only Postgres can produce.
"""

import importlib.util
from collections.abc import AsyncGenerator
from functools import partial
from pathlib import Path
from types import ModuleType

import anyio
import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.anyio

DEFINITIONS = {
    "ix_agent_runs_agent_started": "ON public.agent_runs USING btree (agent_id, started_at)",
    "ix_agent_runs_routine_origin_started": (
        "ON public.agent_runs USING btree (routine_origin_id, started_at) "
        "WHERE (routine_origin_id IS NOT NULL)"
    ),
    "ix_tool_calls_connection_started": (
        "ON public.tool_calls USING btree (mcp_connection_id, started_at) "
        "WHERE (mcp_connection_id IS NOT NULL)"
    ),
    "ix_app_admin_audit_logs_target": (
        "ON public.app_admin_audit_logs USING btree "
        "(organization_id, target_type, target_id, created_at)"
    ),
}
TABLES = ("agent_runs", "tool_calls", "app_admin_audit_logs")
AUDIT_INDEX = "ix_app_admin_audit_logs_target"


def _load_migration() -> ModuleType:
    path = (
        Path(__file__).resolve().parents[2]
        / "alembic"
        / "versions"
        / "0537_housekeeping_detail_indexes.py"
    )
    spec = importlib.util.spec_from_file_location("mig_detail_indexes_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sync_url(schema_url: str) -> str:
    return schema_url.replace("+asyncpg", "+psycopg2")


def _run(schema_url: str, direction: str, *, lock_timeout: str = "0") -> None:
    migration = _load_migration()
    sync_engine = create_engine(
        _sync_url(schema_url), connect_args={"options": f"-c lock_timeout={lock_timeout}"}
    )
    try:
        with sync_engine.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                (migration.upgrade if direction == "up" else migration.downgrade)()
    finally:
        sync_engine.dispose()


def _locks_held_after_upgrade(schema_url: str) -> set[tuple[str, str]]:
    """The locks `upgrade()` holds on the three tables, read inside its own
    transaction - where they stay until the whole upgrade commits."""
    migration = _load_migration()
    sync_engine = create_engine(_sync_url(schema_url))
    try:
        with sync_engine.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                migration.upgrade()
            result = conn.execute(
                text(
                    "SELECT CAST(relation AS regclass)::text, mode FROM pg_locks "
                    "WHERE pid = pg_backend_pid() AND relation = ANY(CAST(:tables AS regclass[]))"
                ),
                {"tables": list(TABLES)},
            )
            return {(row[0], row[1]) for row in result}
    finally:
        sync_engine.dispose()


async def _indexes(engine: AsyncEngine) -> dict[str, tuple[bool, str]]:
    """Each of the four indexes present: whether it is valid, and its definition
    from `ON` onwards."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT c.relname, i.indisvalid, pg_get_indexdef(i.indexrelid) "
                "FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = ANY(:names)"
            ),
            {"names": list(DEFINITIONS)},
        )
        return {
            name: (valid, definition[definition.index(" ON ") + 1 :])
            for name, valid, definition in result.all()
        }


async def _drop_all(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        for name in DEFINITIONS:
            await conn.execute(text(f"DROP INDEX IF EXISTS {name}"))


@pytest.fixture
async def before_0437(engine: AsyncEngine, schema_url: str) -> AsyncGenerator[None]:
    """The schema as it stood before this revision: the models declare the indexes,
    so the tables are built with them and the fixture takes them away."""
    await _drop_all(engine)
    try:
        yield
    finally:
        await _drop_all(engine)
        _run(schema_url, "up")


async def test_upgrade_builds_the_four_indexes(
    engine: AsyncEngine, schema_url: str, before_0437: None
) -> None:
    assert await _indexes(engine) == {}

    _run(schema_url, "up")

    assert await _indexes(engine) == {
        name: (True, definition) for name, definition in DEFINITIONS.items()
    }


async def test_the_models_declare_what_the_migration_builds(engine: AsyncEngine) -> None:
    """`create_all` builds from the models; the same four, with the same columns and
    predicates, so `alembic check` and a fresh deployment agree with an upgraded one."""
    assert await _indexes(engine) == {
        name: (True, definition) for name, definition in DEFINITIONS.items()
    }


async def test_upgrade_is_idempotent(
    engine: AsyncEngine, schema_url: str, before_0437: None
) -> None:
    _run(schema_url, "up")
    _run(schema_url, "up")

    assert set(await _indexes(engine)) == set(DEFINITIONS)


async def test_downgrade_drops_them_and_upgrade_rebuilds_them(
    engine: AsyncEngine, schema_url: str, before_0437: None
) -> None:
    _run(schema_url, "up")
    _run(schema_url, "down")

    assert await _indexes(engine) == {}

    _run(schema_url, "up")

    assert {name for name, (valid, _) in (await _indexes(engine)).items() if valid} == set(
        DEFINITIONS
    )


async def test_valid_prebuilt_indexes_are_kept_without_locking_the_tables(
    engine: AsyncEngine, schema_url: str, before_0437: None
) -> None:
    """An operator who ran the concurrent statements first must get an upgrade that
    takes no `SHARE` lock: `CREATE INDEX IF NOT EXISTS` would take it before finding
    the name taken, and hold it to the commit."""
    migration = _load_migration()
    autocommit = engine.execution_options(isolation_level="AUTOCOMMIT")
    async with autocommit.connect() as conn:
        for statement in migration.CONCURRENT_STATEMENTS:
            await conn.execute(text(statement))

    assert _locks_held_after_upgrade(schema_url) == set()
    assert await _indexes(engine) == {
        name: (True, definition) for name, definition in DEFINITIONS.items()
    }


async def test_an_invalid_index_left_by_a_cancelled_concurrent_build_is_replaced(
    engine: AsyncEngine, schema_url: str, before_0437: None
) -> None:
    """A concurrent build that is cancelled leaves its index INVALID under the name,
    which the planner never uses and `IF NOT EXISTS` alone would keep."""
    migration = _load_migration()
    [statement] = [s for s in migration.CONCURRENT_STATEMENTS if AUDIT_INDEX in s]
    writer = await engine.connect()
    write = await writer.begin()
    await writer.execute(text("LOCK TABLE app_admin_audit_logs IN ROW EXCLUSIVE MODE"))
    try:
        autocommit = engine.execution_options(isolation_level="AUTOCOMMIT")
        async with autocommit.connect() as conn:
            await conn.execute(text("SET statement_timeout = '300ms'"))
            with pytest.raises(DBAPIError):
                await conn.execute(text(statement))
    finally:
        await write.rollback()
        await writer.close()
    assert await _indexes(engine) == {AUDIT_INDEX: (False, DEFINITIONS[AUDIT_INDEX])}

    _run(schema_url, "up")

    assert await _indexes(engine) == {
        name: (True, definition) for name, definition in DEFINITIONS.items()
    }


async def test_an_index_a_concurrent_build_is_still_making_is_not_dropped(
    engine: AsyncEngine, schema_url: str, before_0437: None
) -> None:
    """A build still running is INVALID in the catalog, the same as one that failed.
    Dropping it would wait behind the build and then deadlock with it, so the
    migration stops and says to let the build finish."""
    migration = _load_migration()
    [statement] = [s for s in migration.CONCURRENT_STATEMENTS if AUDIT_INDEX in s]
    autocommit = engine.execution_options(isolation_level="AUTOCOMMIT")

    async def build() -> None:
        async with autocommit.connect() as conn:
            await conn.execute(text(statement))

    # An open writer keeps the build waiting, with its index already in the catalog
    # and still INVALID.
    writer = await engine.connect()
    write = await writer.begin()
    await writer.execute(text("LOCK TABLE app_admin_audit_logs IN ROW EXCLUSIVE MODE"))
    async with anyio.create_task_group() as tg:
        tg.start_soon(build)
        try:
            building = {AUDIT_INDEX: (False, DEFINITIONS[AUDIT_INDEX])}
            with anyio.fail_after(10):
                while await _indexes(engine) != building:  # noqa: ASYNC110
                    await anyio.sleep(0.05)
            with pytest.raises(RuntimeError, match="being built"):
                await anyio.to_thread.run_sync(partial(_run, schema_url, "up", lock_timeout="5s"))
        finally:
            await write.rollback()
            await writer.close()

    assert await _indexes(engine) == {AUDIT_INDEX: (True, DEFINITIONS[AUDIT_INDEX])}
