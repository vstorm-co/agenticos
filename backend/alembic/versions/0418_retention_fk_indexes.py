"""Index the foreign keys retention deletes through, cover the budget sum, lz4 parked state.

**Foreign keys.** Deleting a row runs, for each foreign key that points at it,
a lookup of the referencing rows: a `SET NULL` or a cascade. Without an index
on the referencing column that lookup reads the whole child table, once per
deleted row. The retention sweeps delete conversations, runs, workflow runs,
documents and virtual-table outbox events in batches, so a sweep of a thousand
conversations read `agent_runs` a thousand times. These are the referencing
columns on tables that grow with use and had no index leading with them,
found by listing every unindexed foreign key into the tables retention deletes
from (and what those cascade to). Each is nullable and mostly null, so the
indexes are partial: a lookup by value implies `IS NOT NULL`, and the null rows
cost nothing. `agent_runs.conversation_id` also serves every read of a
conversation's runs, which scanned the table until now.

**The budget sum.** `ix_agent_runs_org_started` keeps its key and gains
`INCLUDE (cost_usd, agent_id, parent_run_id, id)`: the check before every model
request sums `cost_usd` over the month, filtered by those columns and leaving
the asking run out by `id`, and can now answer from the index instead of
fetching every run of the month from the heap. Rebuilt rather than added
beside, so there is still one index to maintain.

**lz4.** `agent_runs.paused_state` (a parked run's history, up to ~2 MiB) and
`conversations.summary_messages` are compressed with lz4 instead of pglz from
now on: several times faster to decompress for a similar size. Only values
written after this are affected; nothing is rewritten. Skipped on a server
built without lz4, where `default_toast_compression` does not offer it.

**Idempotent by name.** A deployment may already carry some of these indexes
under these names, built by hand or by a fork. The catalog is read first and a
valid index of the intended shape is kept, the reason
`0252_index_rag_parent_doc_id` gives: `CREATE INDEX IF NOT EXISTS` would take
the `SHARE` lock before finding the name taken and hold it to the commit. An
invalid one (a failed concurrent build) is dropped and rebuilt, and so is an
`ix_agent_runs_org_started` whose `INCLUDE` list differs from the one above.

**A build still running stops the upgrade.** An invalid index is either a
concurrent build that failed or one still running, and the catalog cannot tell
them apart. Dropping a running one would wait behind the build and then
deadlock with it, and so would building beside it: `CREATE INDEX CONCURRENTLY`
waits for every older transaction, this upgrade's included. So before touching
anything the upgrade looks for another session building an index on any table
it changes, as `0252_index_rag_parent_doc_id` does, and refuses with the tables
named; the build finishes, and the upgrade is run again.

**Not `CONCURRENTLY`**, for the reason `0252_index_rag_parent_doc_id` gives: every
pending revision runs in one transaction. A build takes a `SHARE` lock, so
writes to the table being indexed wait until the upgrade commits.

Revision ID: 0418_retention_fk_indexes
Revises: 0417_member_setup
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from alembic import op

revision: str = "0418_retention_fk_indexes"
down_revision: str | Sequence[str] | None = "0417_member_setup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FOREIGN_KEYS: tuple[tuple[str, str], ...] = (
    ("agent_runs", "conversation_id"),
    ("sandbox_operations", "run_id"),
    ("tool_approvals", "mcp_app_tool_call_id"),
    ("channel_prompts", "approval_id"),
    ("channel_observations", "conversation_id"),
    ("workflow_runs", "reply_conversation_id"),
    ("workflow_runs", "retry_of_run_id"),
    ("workflow_runs", "causation_run_id"),
    ("workflow_files", "producing_node_run_id"),
    ("ingestion_spend", "rag_document_id"),
    ("table_trigger_admissions", "outbox_event_id"),
    ("table_trigger_admissions", "workflow_run_id"),
    ("routine_deliveries", "conversation_id"),
)

_BUDGET_INDEX = "ix_agent_runs_org_started"
_BUDGET_INCLUDE = ("cost_usd", "agent_id", "parent_run_id", "id")

_COMPRESSED: tuple[tuple[str, str], ...] = (
    ("agent_runs", "paused_state"),
    ("conversations", "summary_messages"),
)


def _existing_index(conn: Connection, index: str) -> tuple[bool, str] | None:
    """The index's validity and definition, or None when there is none by this name."""
    row = conn.execute(
        sa.text(
            "SELECT i.indisvalid, pg_get_indexdef(i.indexrelid) FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = current_schema() AND c.relname = :index"
        ),
        {"index": index},
    ).first()
    return None if row is None else (bool(row[0]), str(row[1]))


def _index_build_running(conn: Connection, table: str) -> bool:
    """Whether another session is building an index on `table` right now.

    `pg_stat_progress_create_index` hides the table of another role's build, but
    not its pid; that build holds a lock on the table for its whole run, and
    `pg_locks` shows every session's locks.
    """
    return bool(
        conn.execute(
            sa.text(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_progress_create_index p "
                "JOIN pg_locks l ON l.pid = p.pid "
                "WHERE p.pid <> pg_backend_pid() AND l.locktype = 'relation' "
                "AND l.relation = CAST(:table AS regclass))"
            ),
            {"table": table},
        ).scalar()
    )


def _lz4_available(conn: Connection) -> bool:
    return bool(
        conn.execute(
            sa.text(
                "SELECT 'lz4' = ANY(enumvals) FROM pg_settings "
                "WHERE name = 'default_toast_compression'"
            )
        ).scalar()
    )


def upgrade() -> None:
    conn = op.get_bind()
    tables = dict.fromkeys(
        [table for table, _ in _FOREIGN_KEYS] + [table for table, _ in _COMPRESSED]
    )
    building = [table for table in tables if _index_build_running(conn, table)]
    if building:
        raise RuntimeError(
            f"An index is being built concurrently on {', '.join(building)}. "
            "Let it finish, then run the upgrade again."
        )

    for table, column in _FOREIGN_KEYS:
        name = f"ix_{table}_{column}"
        existing = _existing_index(conn, name)
        if existing is not None and existing[0]:
            continue
        op.drop_index(name, table_name=table, if_exists=True)
        op.create_index(
            name,
            table,
            [column],
            postgresql_where=sa.text(f"{column} IS NOT NULL"),
        )

    existing = _existing_index(conn, _BUDGET_INDEX)
    covering = f"INCLUDE ({', '.join(_BUDGET_INCLUDE)})"
    if existing is None or not existing[0] or not existing[1].endswith(covering):
        op.drop_index(_BUDGET_INDEX, table_name="agent_runs", if_exists=True)
        op.create_index(
            _BUDGET_INDEX,
            "agent_runs",
            ["organization_id", "started_at"],
            postgresql_include=list(_BUDGET_INCLUDE),
        )

    if _lz4_available(conn):
        for table, column in _COMPRESSED:
            op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} SET COMPRESSION lz4")


def downgrade() -> None:
    for table, column in _COMPRESSED:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} SET COMPRESSION DEFAULT")
    op.drop_index(_BUDGET_INDEX, table_name="agent_runs")
    op.create_index(_BUDGET_INDEX, "agent_runs", ["organization_id", "started_at"])
    for table, column in reversed(_FOREIGN_KEYS):
        op.drop_index(f"ix_{table}_{column}", table_name=table)
