"""Migration `0418_retention_fk_indexes`: idempotent by name, and reversible.

Run against real PostgreSQL, on a scratch database holding only the columns the
revision indexes. A deployment may already carry some of these indexes under the
same names, so the upgrade has to keep a valid one, bring a covering index of an
older shape up to date, and be safe to run twice.
"""

import importlib.util
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from app.core.config import settings

SCRATCH_DATABASE = f"agenticos_retention_fk_indexes_test_p{os.getpid()}"
_MIGRATION = Path(__file__).parents[1] / "alembic" / "versions" / "0418_retention_fk_indexes.py"

_TABLES: dict[str, tuple[str, ...]] = {
    "agent_runs": (
        "conversation_id uuid",
        "organization_id uuid",
        "started_at timestamptz",
        "cost_usd numeric",
        "agent_id uuid",
        "parent_run_id uuid",
        "paused_state jsonb",
    ),
    "conversations": ("summary_messages jsonb",),
    "sandbox_operations": ("run_id uuid",),
    "tool_approvals": ("mcp_app_tool_call_id uuid",),
    "channel_prompts": ("approval_id uuid",),
    "channel_observations": ("conversation_id uuid",),
    "workflow_runs": (
        "reply_conversation_id uuid",
        "retry_of_run_id uuid",
        "causation_run_id uuid",
    ),
    "workflow_files": ("producing_node_run_id uuid",),
    "ingestion_spend": ("rag_document_id uuid",),
    "table_trigger_admissions": ("outbox_event_id uuid", "workflow_run_id uuid"),
    "routine_deliveries": ("conversation_id uuid",),
}


def _url(database: str) -> str:
    return f"{settings.DATABASE_URL_SYNC.rsplit('/', 1)[0]}/{database}"


def _outside_a_transaction(url: str, statement: str) -> None:
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql(statement)
    finally:
        engine.dispose()


def _server_reachable(url: str) -> bool:
    engine = create_engine(url)
    try:
        with engine.connect():
            return True
    except Exception:
        return False
    finally:
        engine.dispose()


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("retention_fk_indexes_migration", _MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    maintenance = _url("postgres")
    if not _server_reachable(maintenance):
        pytest.skip("No database reachable - start one with `make docker-db`")
    drop = f'DROP DATABASE IF EXISTS "{SCRATCH_DATABASE}" WITH (FORCE)'
    _outside_a_transaction(maintenance, drop)
    _outside_a_transaction(maintenance, f'CREATE DATABASE "{SCRATCH_DATABASE}"')
    scratch = create_engine(_url(SCRATCH_DATABASE))
    try:
        yield scratch
    finally:
        scratch.dispose()
        _outside_a_transaction(maintenance, drop)


@pytest.fixture
def tables(engine: Engine) -> Engine:
    with engine.begin() as connection:
        for table, columns in _TABLES.items():
            connection.execute(text(f"DROP TABLE IF EXISTS {table}"))
            connection.execute(
                text(f"CREATE TABLE {table} (id uuid PRIMARY KEY, {', '.join(columns)})")
            )
        connection.execute(
            text(
                "CREATE INDEX ix_agent_runs_org_started ON agent_runs (organization_id, started_at)"
            )
        )
    return engine


def _run(engine: Engine, direction: str) -> None:
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        getattr(_migration(), direction)()


def _indexes(engine: Engine) -> dict[str, str]:
    """Each non-primary index by name, with its definition."""
    with engine.begin() as connection:
        rows = connection.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = current_schema() AND indexname LIKE 'ix\\_%'"
            )
        )
        return {str(name): str(definition) for name, definition in rows.tuples()}


def _index_oid(engine: Engine, name: str) -> int:
    with engine.begin() as connection:
        return int(connection.execute(text(f"SELECT '{name}'::regclass::oid")).scalar_one())


def _lz4_offered(engine: Engine) -> bool:
    with engine.begin() as connection:
        return bool(
            connection.execute(
                text(
                    "SELECT 'lz4' = ANY(enumvals) FROM pg_settings "
                    "WHERE name = 'default_toast_compression'"
                )
            ).scalar()
        )


def _compression(engine: Engine, table: str, column: str) -> str:
    with engine.begin() as connection:
        return str(
            connection.execute(
                text(
                    "SELECT attcompression FROM pg_attribute "
                    "WHERE attrelid = CAST(:table AS regclass) AND attname = :column"
                ),
                {"table": table, "column": column},
            ).scalar_one()
        )


_FOREIGN_KEY_INDEXES = {
    "ix_agent_runs_conversation_id",
    "ix_sandbox_operations_run_id",
    "ix_tool_approvals_mcp_app_tool_call_id",
    "ix_channel_prompts_approval_id",
    "ix_channel_observations_conversation_id",
    "ix_workflow_runs_reply_conversation_id",
    "ix_workflow_runs_retry_of_run_id",
    "ix_workflow_runs_causation_run_id",
    "ix_workflow_files_producing_node_run_id",
    "ix_ingestion_spend_rag_document_id",
    "ix_table_trigger_admissions_outbox_event_id",
    "ix_table_trigger_admissions_workflow_run_id",
    "ix_routine_deliveries_conversation_id",
}
_COVERING = "INCLUDE (cost_usd, agent_id, parent_run_id, id)"


def test_upgrade_indexes_the_foreign_keys_and_covers_the_monthly_spend_sum(tables: Engine) -> None:
    _run(tables, "upgrade")

    indexes = _indexes(tables)
    assert set(indexes) == _FOREIGN_KEY_INDEXES | {"ix_agent_runs_org_started"}
    assert indexes["ix_agent_runs_org_started"].endswith(_COVERING)
    if _lz4_offered(tables):
        assert _compression(tables, "agent_runs", "paused_state") == "l"
        assert _compression(tables, "conversations", "summary_messages") == "l"
    assert indexes["ix_agent_runs_conversation_id"].endswith("WHERE (conversation_id IS NOT NULL)")

    _run(tables, "downgrade")

    indexes = _indexes(tables)
    assert set(indexes) == {"ix_agent_runs_org_started"}
    assert "INCLUDE" not in indexes["ix_agent_runs_org_started"]
    assert _compression(tables, "agent_runs", "paused_state") == ""


def test_upgrade_keeps_an_index_already_there_and_runs_twice(tables: Engine) -> None:
    # The shape a deployment that built these ahead of upstream carries: one
    # foreign-key index under its name, and the covering index without `id`.
    with tables.begin() as connection:
        connection.execute(
            text(
                "CREATE INDEX ix_workflow_runs_retry_of_run_id ON workflow_runs "
                "(retry_of_run_id) WHERE retry_of_run_id IS NOT NULL"
            )
        )
        connection.execute(text("DROP INDEX ix_agent_runs_org_started"))
        connection.execute(
            text(
                "CREATE INDEX ix_agent_runs_org_started ON agent_runs "
                "(organization_id, started_at) INCLUDE (cost_usd, agent_id, parent_run_id)"
            )
        )
    kept = _index_oid(tables, "ix_workflow_runs_retry_of_run_id")

    _run(tables, "upgrade")
    covering = _index_oid(tables, "ix_agent_runs_org_started")
    _run(tables, "upgrade")

    indexes = _indexes(tables)
    assert set(indexes) == _FOREIGN_KEY_INDEXES | {"ix_agent_runs_org_started"}
    assert indexes["ix_agent_runs_org_started"].endswith(_COVERING)
    assert _index_oid(tables, "ix_workflow_runs_retry_of_run_id") == kept
    assert _index_oid(tables, "ix_agent_runs_org_started") == covering

    _run(tables, "downgrade")


def _invalid_index_present(engine: Engine, name: str) -> bool:
    with engine.begin() as connection:
        return bool(
            connection.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM pg_index i JOIN pg_class c "
                    "ON c.oid = i.indexrelid WHERE c.relname = :name AND NOT i.indisvalid)"
                ),
                {"name": name},
            ).scalar()
        )


def test_upgrade_stops_while_a_concurrent_build_is_still_running(tables: Engine) -> None:
    # An operator's `CREATE INDEX CONCURRENTLY` that has not finished is an
    # invalid index in the catalog, like a failed one. Dropping it, or building
    # beside it, would deadlock with the build; the upgrade refuses instead.
    name = "ix_agent_runs_conversation_id"
    writer = tables.connect()
    writer_transaction = writer.begin()
    # An open write on the table holds the concurrent build in its first wait,
    # after it has recorded the index as invalid.
    writer.execute(text("INSERT INTO agent_runs (id) VALUES (gen_random_uuid())"))
    builder = create_engine(tables.url, isolation_level="AUTOCOMMIT")
    errors: list[BaseException] = []

    def build() -> None:
        try:
            with builder.connect() as connection:
                connection.exec_driver_sql(
                    f"CREATE INDEX CONCURRENTLY {name} ON agent_runs (conversation_id) "
                    "WHERE conversation_id IS NOT NULL"
                )
        except OperationalError as exc:
            errors.append(exc)

    thread = threading.Thread(target=build)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not _invalid_index_present(tables, name):
            assert time.monotonic() < deadline, "the concurrent build never started"
            time.sleep(0.05)

        with pytest.raises(RuntimeError, match="being built concurrently on agent_runs"):
            _run(tables, "upgrade")
        assert _indexes(tables).keys() == {name, "ix_agent_runs_org_started"}
    finally:
        writer_transaction.commit()
        writer.close()
        thread.join(timeout=30)
        builder.dispose()
    assert errors == []

    _run(tables, "upgrade")
    assert _indexes(tables).keys() == _FOREIGN_KEY_INDEXES | {"ix_agent_runs_org_started"}
    _run(tables, "downgrade")
